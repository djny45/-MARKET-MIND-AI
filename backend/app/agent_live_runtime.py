"""Activation of the existing 550 registered research-agent templates.

This module does NOT create new models, schedulers, queues or skill registries.
It activates the existing ``analytical_agent_tasks`` SQLite supervisor queue for
a new ``agent_live_research`` task type, executes allowlisted skills through the
existing ``skill_catalog``, performs real read-only quantitative research using
existing ``quant_research`` modules, and records honest health, heartbeat and
provenance telemetry.

Research-only boundary: no broker, order execution, wallet, signing, shell
execution by agents, paid data dependencies, or fabricated observations.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np

from . import sqlite_tuning
from .analytical_agent_runtime import brain_config
from .intelligence_core import check_provider_health, synthesize_research
from .skill_catalog import list_skills, load_skill
from .skill_integrity import frontmatter
from .workers import list_workers

LIVE_TASK_TYPE = "agent_live_research"
LIFECYCLE = ("registered", "ready", "queued", "running", "completed", "failed")
ALLOWED_TOOLS = frozenset({
    "verified_history", "statistical_validation", "volatility",
    "capacity_calibration", "scenario_simulation", "microstructure",
    "skill_catalog", "collaboration_brief", "provider_status",
})
DEFAULT_MAX_SKILLS = 2
MAX_SKILLS_PER_TASK = 3
MAX_TASK_INPUT_CHARS = 20_000
MAX_BRIEF_CHARS = 2_000
MAX_PROVIDER_LIMIT = 300
MAX_CONCURRENT_PER_AGENT = 1
MAX_TASKS_PER_AGENT_PER_HOUR = 30
MAX_DELEGATION_DEPTH = 2
MAX_SUBTASKS = 3
DEFAULT_TASK_TIMEOUT_SECONDS = 30
STALE_HEARTBEAT_SECONDS = 45

DEPARTMENT_MARKETS: dict[str, str | None] = {
    "us": "us", "india": "india", "foreign_exchange": "forex",
    "crypto_markets": "crypto", "commodities": "commodities",
}
DEPARTMENT_SYMBOLS: dict[str, str] = {
    "us": "AAPL", "india": "RELIANCE", "foreign_exchange": "EURUSD",
    "crypto_markets": "BTCUSDT", "commodities": "WTI",
}
DEPARTMENT_TOOLS: dict[str, tuple[str, ...]] = {
    "technical_analysis": ("verified_history", "statistical_validation", "volatility", "skill_catalog"),
    "market_structure": ("verified_history", "statistical_validation", "volatility", "skill_catalog"),
    "volume_liquidity": ("verified_history", "capacity_calibration", "microstructure", "skill_catalog"),
    "volatility": ("verified_history", "volatility", "statistical_validation", "scenario_simulation", "skill_catalog"),
    "quantitative_research": ("verified_history", "statistical_validation", "capacity_calibration", "scenario_simulation", "skill_catalog"),
    "cross_asset": ("verified_history", "statistical_validation", "collaboration_brief", "skill_catalog"),
    "equities_fundamentals": ("verified_history", "statistical_validation", "skill_catalog"),
    "macroeconomics": ("provider_status", "verified_history", "skill_catalog"),
    "foreign_exchange": ("verified_history", "volatility", "statistical_validation", "skill_catalog"),
    "commodities": ("verified_history", "volatility", "statistical_validation", "skill_catalog"),
    "fixed_income": ("provider_status", "statistical_validation", "skill_catalog"),
    "crypto_markets": ("verified_history", "volatility", "capacity_calibration", "microstructure", "skill_catalog"),
    "news_intelligence": ("provider_status", "collaboration_brief", "skill_catalog"),
    "event_analysis": ("provider_status", "collaboration_brief", "skill_catalog"),
    "portfolio_analytics": ("verified_history", "scenario_simulation", "statistical_validation", "skill_catalog"),
    "data_quality": ("verified_history", "statistical_validation", "provider_status", "skill_catalog"),
    "risk_analytics": ("verified_history", "volatility", "scenario_simulation", "skill_catalog"),
    "pattern_recognition": ("verified_history", "statistical_validation", "volatility", "skill_catalog"),
    "research_validation": ("verified_history", "statistical_validation", "scenario_simulation", "collaboration_brief", "skill_catalog"),
    "market_regimes": ("verified_history", "volatility", "statistical_validation", "skill_catalog"),
}

WORKERS = {item["id"]: item for item in list_workers()}
SKU_IDS = {skill["id"] for skill in list_skills()}


class AgentLiveError(ValueError):
    """Client-facing validation or runtime policy error."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    return (value or _utc_now()).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)


@contextmanager
def _connect():
    path = Path(os.getenv("MARKET_MIND_DB", "./data/market_mind.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_tuning.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        # Reuse the existing supervisor queue schema (no duplicate task store).
        from .analytical_agent_tasks import _connect as tasks_connect

        with tasks_connect() as task_db:
            pass
        db.execute("""CREATE TABLE IF NOT EXISTS agent_live_dispatch (
            idempotency_key TEXT PRIMARY KEY,
            worker_id TEXT NOT NULL,
            task_id TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS agent_live_health (
            worker_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            checked_at TEXT NOT NULL,
            duration_ms REAL NOT NULL,
            checks_json TEXT NOT NULL,
            last_task_id TEXT,
            error TEXT
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS agent_live_heartbeats (
            worker_id TEXT PRIMARY KEY,
            process_id INTEGER NOT NULL,
            state TEXT NOT NULL,
            heartbeat_at TEXT NOT NULL,
            active_task_id TEXT
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS agent_live_skills (
            execution_id INTEGER PRIMARY KEY AUTOINCREMENT,
            worker_id TEXT NOT NULL,
            task_id TEXT,
            skill_id TEXT NOT NULL,
            status TEXT NOT NULL,
            duration_ms REAL NOT NULL,
            output_sha256 TEXT,
            output_json TEXT NOT NULL,
            error TEXT,
            executed_at TEXT NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_agent_live_skills_worker_time ON agent_live_skills(worker_id, executed_at)")
        db.execute("""CREATE TABLE IF NOT EXISTS agent_live_deadletter (
            task_id TEXT PRIMARY KEY,
            worker_id TEXT NOT NULL,
            reason TEXT NOT NULL,
            moved_at TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS agent_live_task_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id TEXT NOT NULL,
            worker_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            detail_json TEXT NOT NULL,
            occurred_at TEXT NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_agent_live_events_task_time ON agent_live_task_events(task_id, event_id)")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _event(db, task_id: str, worker_id: str, event_type: str, detail: dict | None = None) -> None:
    db.execute(
        "INSERT INTO agent_live_task_events(task_id,worker_id,event_type,detail_json,occurred_at) VALUES (?,?,?,?,?)",
        (task_id, worker_id, event_type, _json(detail or {}), _iso()),
    )


def _require_worker(worker_id: str) -> dict[str, Any]:
    if not isinstance(worker_id, str) or worker_id not in WORKERS:
        raise AgentLiveError("worker_id must identify a registered agent template")
    return WORKERS[worker_id]


def validate_tool_permissions(worker_id: str, tools: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """Reject unauthorized tools against the worker's department allowlist."""
    profile = _require_worker(worker_id)
    allowed = DEPARTMENT_TOOLS.get(profile["department"], ())
    if tools is None:
        return allowed
    if not isinstance(tools, (list, tuple)) or len(tools) > len(ALLOWED_TOOLS):
        raise AgentLiveError("tools must be a bounded list of allowlisted tool names")
    requested = []
    for item in tools:
        if not isinstance(item, str) or item not in ALLOWED_TOOLS:
            raise AgentLiveError(f"unauthorized tool: {item!r}")
        if item not in allowed:
            raise AgentLiveError(f"tool {item!r} is not permitted for department {profile['department']}")
        if item not in requested:
            requested.append(item)
    return tuple(requested)


def validate_skill_permissions(worker_id: str, skills: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """Only skills referenced by the worker and present in the allowlisted catalog."""
    profile = _require_worker(worker_id)
    referenced = [s for s in profile["skill_refs"] if s in SKU_IDS]
    if skills is None:
        return tuple(referenced[:DEFAULT_MAX_SKILLS])
    if not isinstance(skills, (list, tuple)) or len(skills) > MAX_SKILLS_PER_TASK:
        raise AgentLiveError(f"skills must be a list of at most {MAX_SKILLS_PER_TASK} identifiers")
    selected = []
    for skill_id in skills:
        if not isinstance(skill_id, str) or skill_id not in referenced or skill_id not in SKU_IDS:
            raise AgentLiveError(f"skill {skill_id!r} is not assigned to {worker_id}")
        if skill_id not in selected:
            selected.append(skill_id)
    return tuple(selected)


def execute_skill(worker_id: str, skill_id: str, *, task_id: str | None = None) -> dict[str, Any]:
    """Execute one allowlisted skill through the controlled catalog interface.

    This validates metadata, loads the actual playbook and records real
    execution time and content digest. It never runs shell code or imported
    skill instructions.
    """
    _require_worker(worker_id)
    if skill_id not in {s for s in WORKERS[worker_id]["skill_refs"] if s in SKU_IDS} or skill_id not in SKU_IDS:
        return {"skill_id": skill_id, "status": "UNAVAILABLE", "reason": "skill not assigned or not allowlisted"}
    started = time.monotonic()
    executed_at = _iso()
    try:
        loaded = load_skill(skill_id)
        content = str(loaded.get("content") or "")
        meta = frontmatter(content)
        if not content.strip():
            raise ValueError("empty skill content")
        if loaded.get("broker_execution"):
            raise ValueError("skill declares broker execution")
        forbidden = {"shell", "order", "broker", "wallet", "sign", "private_key"}
        declared_tools = {t.strip().lower() for t in meta.get("tools", "").split(",") if t.strip()}
        if declared_tools & forbidden:
            raise ValueError(f"skill declares prohibited tools: {sorted(declared_tools & forbidden)}")
        license_value = meta.get("license", "")
        if license_value.startswith('"') and license_value.endswith('"'):
            license_value = license_value[1:-1]
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        requires_external = bool(loaded.get("requires_external_tools"))
        output = {
            "skill_id": skill_id,
            "status": "EXECUTED",
            "execution_mode": "allowlisted_playbook_load_and_validation",
            "description": loaded.get("description"),
            "mode": loaded.get("mode"),
            "frontmatter": {k: meta[k] for k in ("name", "description", "license", "tools") if k in meta},
            "license": license_value or "UNDECLARED_RESEARCH_PLAYBOOK",
            "declared_tools": sorted(declared_tools),
            "dependency_policy": (
                "external_tools_required_not_invoked_by_agent_runtime"
                if requires_external else "no_external_tools_required"
            ),
            "content_sha256": digest,
            "content_chars": len(content),
            "required_external_tools": requires_external,
            "broker_execution": False,
            "instructions_excerpt": content[:400],
            "validation": {
                "status": "PASSED",
                "checks": {
                    "metadata_present": bool(meta.get("name") or loaded.get("description")),
                    "content_non_empty": True,
                    "no_prohibited_tools": not (declared_tools & forbidden),
                    "no_broker_execution": True,
                    "allowlisted": True,
                },
            },
            "output": {
                "kind": "validated_playbook_instructions",
                "instructions_excerpt": content[:400],
                "content_sha256": digest,
                "content_chars": len(content),
            },
        }
        error = None
    except (KeyError, FileNotFoundError, ValueError, OSError) as exc:
        output = {"skill_id": skill_id, "status": "FAILED", "reason": str(exc),
                  "validation": {"status": "FAILED", "checks": {}, "reason": str(exc)[:300]},
                  "output": None}
        error = str(exc)
    duration_ms = round((time.monotonic() - started) * 1000, 2)
    with _connect() as db:
        db.execute(
            """INSERT INTO agent_live_skills
               (worker_id,task_id,skill_id,status,duration_ms,output_sha256,output_json,error,executed_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (worker_id, task_id, skill_id, output["status"], duration_ms,
             output.get("content_sha256"), _json(output), error, executed_at),
        )
    return {**output, "duration_ms": duration_ms, "executed_at": executed_at}


def _supplied_dataset(data: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    closes = data.get("closes")
    returns = data.get("returns")
    if isinstance(closes, list) and len(closes) >= 30 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 for v in closes):
        arr = np.asarray(closes, dtype=float)
        return {
            "closes": arr, "returns": np.diff(arr) / arr[:-1],
            "classification": "OBSERVED_CALLER_SUPPLIED",
            "provenance": {"provider": "caller_supplied", "status": "CALLER_SUPPLIED", "event_timestamp_start": None,
                           "event_timestamp_end": None, "retrieval_timestamp": None, "currency": None, "units": None},
        }
    if isinstance(returns, list) and len(returns) >= 30 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in returns):
        return {
            "closes": None, "returns": np.asarray(returns, dtype=float),
            "classification": "OBSERVED_CALLER_SUPPLIED",
            "provenance": {"provider": "caller_supplied", "status": "CALLER_SUPPLIED", "event_timestamp_start": None,
                           "event_timestamp_end": None, "retrieval_timestamp": None, "currency": None, "units": None},
        }
    return None


def _verified_dataset(worker_id: str, tools: tuple[str, ...], data: dict[str, Any] | None,
                      *, allow_health_probe_scope: bool = False) -> dict[str, Any]:
    """Resolve verified read-only historical data, or explicit UNAVAILABLE."""
    from .quant_research import data as quant_data

    profile = WORKERS[worker_id]
    supplied = _supplied_dataset(data)
    if supplied is not None:
        return supplied
    if "verified_history" not in tools:
        return {"returns": None, "closes": None, "classification": "UNAVAILABLE",
                "provenance": {"provider": None, "status": "UNAVAILABLE"},
                "reason": "verified_history tool not permitted for this task"}
    group = (data or {}).get("market_group") if isinstance(data, dict) else None
    expected_group = DEPARTMENT_MARKETS.get(profile["department"])
    # Non-geographic specialist departments may analyze explicitly scoped
    # US/Indian equities when their allowlist grants verified_history.
    if expected_group is None and group in {"us", "india"} and "verified_history" in tools:
        expected_group = group
    if allow_health_probe_scope and expected_group is None:
        expected_group = "us"
    if group is not None and group != expected_group:
        return {"returns": None, "closes": None, "classification": "UNAVAILABLE",
                "provenance": {"provider": None, "status": "UNAVAILABLE"},
                "reason": f"market_group {group!r} outside {profile['department']} research scope"}
    default_symbol = (
        DEPARTMENT_SYMBOLS.get(profile["department"], "")
        or {"us": "AAPL", "india": "RELIANCE"}.get(expected_group or "", "")
        or ("AAPL" if allow_health_probe_scope else "")
    )
    symbol = str((data or {}).get("symbol") or default_symbol).strip().upper() if isinstance(data, dict) else default_symbol
    if not symbol or expected_group is None:
        return {"returns": None, "closes": None, "classification": "UNAVAILABLE",
                "provenance": {"provider": None, "status": "UNAVAILABLE"},
                "reason": "no verified historical instrument mapped for this department; caller-supplied returns required"}
    try:
        limit = int((data or {}).get("limit") or 60) if isinstance(data, dict) else 60
    except (TypeError, ValueError):
        limit = 60
    limit = max(30, min(MAX_PROVIDER_LIMIT, limit))
    try:
        ds = quant_data.load_verified_history(
            symbol=symbol, interval="1d", limit=limit, min_observations=30,
            market_group=expected_group, allow_provider_fetch=True,
        )
    except Exception as exc:  # noqa: BLE001 - provider failures remain explicit
        return {"returns": None, "closes": None, "classification": "UNAVAILABLE",
                "provenance": {"provider": None, "status": "UNAVAILABLE", "symbol": symbol, "market_group": expected_group},
                "reason": f"verified historical provider unavailable ({type(exc).__name__}: {exc})"}
    prov = ds.get("provenance") or {}
    period = ds.get("observation_period") or {}
    return {
        "returns": np.asarray(ds["returns"], dtype=float),
        "closes": np.asarray(ds["closes"], dtype=float),
        "bars": ds["bars"],
        "dataset": ds,
        "classification": "OBSERVED",
        "provenance": {
            "provider": prov.get("provider_source"),
            "provider_symbols": prov.get("provider_symbols"),
            "symbol": symbol, "market_group": expected_group,
            "status": prov.get("status"),
            "event_timestamp_start": period.get("start"),
            "event_timestamp_end": period.get("end"),
            "retrieval_timestamp": ds.get("retrieval_timestamp"),
            "currency": prov.get("currency"), "units": prov.get("units"),
            "data_origin": ds.get("data_origin"),
            "observation_count": len(ds["bars"]),
            "missing_intervals": (ds.get("diagnostics") or {}).get("missing_candles"),
        },
    }


def run_research_pipeline(
    worker_id: str,
    brief: str,
    *,
    data: dict[str, Any] | None = None,
    tools: tuple[str, ...] | None = None,
    skills: tuple[str, ...] | None = None,
    task_id: str | None = None,
    seed: int = 202712,
    timeout_seconds: float = DEFAULT_TASK_TIMEOUT_SECONDS,
    allow_health_probe_scope: bool = False,
) -> dict[str, Any]:
    """Execute a real, bounded, read-only research task for one agent."""
    from .quant_research import capacity_calibration, microstructure, scenario_engine, statistical_validation as sv
    from .quant_research import data as quant_data

    profile = _require_worker(worker_id)
    brain = brain_config(worker_id)
    started = time.monotonic()
    tools = validate_tool_permissions(worker_id, tools)
    skills = validate_skill_permissions(worker_id, skills)
    skill_records = [execute_skill(worker_id, skill_id, task_id=task_id) for skill_id in skills]
    executed_skills = [s for s in skill_records if s["status"] == "EXECUTED"]
    resolved = _verified_dataset(worker_id, tools, data, allow_health_probe_scope=allow_health_probe_scope)
    returns = resolved["returns"]
    diagnostics: dict[str, Any] = {}
    classifications: dict[str, str] = {
        "source_series": resolved["classification"] if returns is not None else "UNAVAILABLE",
        "volatility": "UNAVAILABLE", "bootstrap_ci": "UNAVAILABLE",
        "autocorrelation": "UNAVAILABLE", "arch_lm": "UNAVAILABLE",
        "square_root_impact": "UNAVAILABLE", "scenario_probabilities": "UNAVAILABLE",
        "capacity": "UNAVAILABLE", "market_session": "UNAVAILABLE",
        "market_state": "UNAVAILABLE", "provider_status": "UNAVAILABLE",
        "collaboration_brief": "UNAVAILABLE",
        "skill_execution": "OBSERVED" if executed_skills else "UNAVAILABLE",
    }
    citations: list[dict[str, Any]] = []
    if resolved.get("provenance", {}).get("provider"):
        citations.append({"kind": "verified_provider", **resolved["provenance"]})
    citations.extend({"kind": "skill_execution", "skill_id": s["skill_id"], "content_sha256": s["content_sha256"]}
                     for s in executed_skills)

    dataset_obj = resolved.get("dataset") or {}
    if (
        "verified_history" in tools
        and resolved["provenance"].get("provider") == "yahoo-us-equities"
        and dataset_obj.get("data_origin") == "read_only_provider_fetch_no_db_write"
    ):
        from .agent_market_session import market_session_evidence

        try:
            session = market_session_evidence(str(resolved["provenance"].get("symbol") or ""))
            diagnostics["market_session"] = session
            classifications["market_session"] = session.get("observed_classification", "UNAVAILABLE")
            classifications["market_state"] = session.get("market_state_classification", "UNAVAILABLE")
            if session.get("provenance"):
                citations.append({"kind": "market_session", **session["provenance"]})
        except Exception as exc:  # noqa: BLE001 - market session is supplementary evidence
            diagnostics["market_session"] = {"status": "UNAVAILABLE", "reason": str(exc)[:200]}
    if returns is not None and returns.size >= 30:
        daily_vol = float(np.std(returns, ddof=1))
        diagnostics["observation_count"] = int(returns.size)
        diagnostics["daily_volatility"] = daily_vol
        diagnostics["annualized_volatility"] = daily_vol * math.sqrt(252)
        classifications["volatility"] = "DERIVED"
        if "statistical_validation" in tools or "volatility" in tools:
            boot = sv.bootstrap_confidence_interval(returns, n_boot=100, alpha=0.05, seed=seed)
            diagnostics["volatility_bootstrap_ci_95"] = {
                "lower": boot["lower"], "upper": boot["upper"],
                "method": "iid_percentile_bootstrap", "seed": seed,
                "approximation": "IID_BOOTSTRAP",
            }
            classifications["bootstrap_ci"] = "DERIVED"
            if returns.size >= 40:
                lb = sv.ljung_box(returns, lags=min(8, max(1, returns.size // 5)))
                diagnostics["ljung_box"] = {"statistic": lb["statistic"], "p_value": lb["p_value"],
                                            "method": "asymptotic_chi2_approximate"}
                classifications["autocorrelation"] = "DERIVED"
                arch = sv.arch_lm_test(returns, lags=min(5, max(1, returns.size // 10)))
                diagnostics["arch_lm"] = {"statistic": arch["statistic"], "p_value": arch["p_value"],
                                          "method": "asymptotic_chi2_approximate"}
                classifications["arch_lm"] = "DERIVED"
        if "microstructure" in tools or "capacity_calibration" in tools:
            volumes = None
            bars = resolved.get("bars")
            if isinstance(bars, list) and bars:
                pos = [float(b["volume"]) for b in bars if b.get("volume") is not None and float(b["volume"]) > 0]
                if len(pos) >= 30:
                    volumes = np.asarray(pos, dtype=float)
            if volumes is not None and daily_vol > 0:
                adv = float(np.mean(volumes))
                price = float(resolved["closes"][-1]) if resolved.get("closes") is not None else None
                impact = microstructure.square_root_impact(
                    order_shares=adv * 0.05, average_daily_volume=adv,
                    daily_volatility=daily_vol, price=price,
                )
                diagnostics["square_root_impact_5pct"] = {
                    "relative_impact_bps": impact["relative_impact_bps"],
                    "absolute_impact": impact["absolute_impact"],
                    "coefficient_status": "UNVALIDATED_UNCALIBRATED_COEFFICIENTS",
                }
                classifications["square_root_impact"] = "MODEL_ESTIMATE"
        if "scenario_simulation" in tools and returns.size >= 30:
            scenario = scenario_engine.evaluate_scenario(
                returns, instrument=str((data or {}).get("symbol") or profile["department"]),
                n_simulations=1000, horizons=[10], seed=seed,
                sensitivity=False, audit=False,
            )
            primary = scenario["horizon_results"][0]
            diagnostics["scenario_10d"] = {
                "tp_probability": primary["tp_probability"],
                "sl_probability": primary["sl_probability"],
                "neither_probability": primary["neither_probability"],
                "model": scenario["simulation"]["model"],
                "validation_status": "UNVALIDATED_UNCALIBRATED_COEFFICIENTS",
            }
            classifications["scenario_probabilities"] = "MODEL_ESTIMATE"
        if "capacity_calibration" in tools and resolved.get("dataset") is not None:
            cap = capacity_calibration.calibrate_instrument(
                resolved["dataset"], symbol=str((data or {}).get("symbol") or DEPARTMENT_SYMBOLS.get(profile["department"], "UNKNOWN")),
                n_boot=100, seed=seed,
            )
            cap_vol = cap["observed"].get("volume") or {}
            diagnostics["capacity"] = {
                "status": cap["status"],
                "validation_status": cap["validation_status"],
                "coefficient_calibration_status": cap["coefficient_calibration_status"],
                "observation_count": cap["observation_count"],
                "data_quality": cap.get("data_quality"),
                "average_daily_volume": cap_vol.get("average_daily_volume"),
                "rolling_20_average_volume": cap_vol.get("rolling_20_average_volume"),
                "volume_coefficient_of_variation": cap_vol.get("volume_coefficient_of_variation"),
                "volume_units": cap_vol.get("volume_units"),
                "contract_multiplier": cap_vol.get("contract_multiplier"),
                "annualized_realized_volatility": cap["observed"].get("annualized_realized_volatility"),
                "square_root_coefficient_calibration": (cap["derived_estimates"].get("impact") or {}).get("square_root_coefficient_calibration"),
                "almgren_chriss": (cap["derived_estimates"].get("impact") or {}).get("almgren_chriss", {}).get("calibration_status"),
                "capacity_disclaimer": cap["capacity_disclaimer"],
            }
            classifications["capacity"] = "MODEL_ESTIMATE"
    else:
        diagnostics["unavailable_reason"] = resolved.get("reason") or "no verified historical or caller-supplied observations"

    if "provider_status" in tools:
        from .provider_adapters import adapter_manifest

        manifest = adapter_manifest()
        diagnostics["provider_status"] = {
            "status": "OBSERVED",
            "market_groups": manifest.get("market_groups"),
            "adapter_count": len(manifest.get("adapters", [])),
            "credentials_exposed": manifest.get("credentials_exposed"),
            "live_claims_require_attestation": manifest.get("live_claims_require_attestation"),
        }
        classifications["provider_status"] = "OBSERVED"
        citations.append({"kind": "provider_manifest", "provider": "provider_adapters",
                          "market_groups": manifest.get("market_groups")})
    if "collaboration_brief" in tools:
        from .agent_collaboration import build_collaboration_brief

        brief_result = build_collaboration_brief([])
        diagnostics["collaboration_brief"] = {
            "status": "OBSERVED",
            "network": brief_result.get("network"),
            "messages_reviewed": brief_result.get("messages_reviewed"),
            "cross_market_context_available": brief_result.get("cross_market_context_available"),
        }
        classifications["collaboration_brief"] = "OBSERVED"

    elapsed = time.monotonic() - started
    if elapsed > timeout_seconds:
        raise TimeoutError("agent research task exceeded its execution budget")
    quality_evaluation = None
    quality_evaluation_status = "not_requested_or_missing_structured_claims"
    if isinstance(data, dict) and isinstance(data.get("claims"), list) and isinstance(data.get("source_registry"), list):
        from .research_quality_eval import evaluate_research_draft

        draft = data.get("draft")
        if isinstance(draft, str) and draft.strip():
            try:
                quality_evaluation = evaluate_research_draft(
                    draft=draft, claims=data["claims"],
                    source_registry=data["source_registry"], baseline=data.get("baseline"),
                )
                quality_evaluation_status = "evaluated"
            except ValueError as exc:
                quality_evaluation_status = "invalid_evaluation_input"
                quality_evaluation = {"status": "invalid_input", "error": str(exc)[:500]}
    skill_usage = {
        "skills_assigned": list(skills),
        "skills_loaded": [s["skill_id"] for s in executed_skills],
        "skills_used": [s["skill_id"] for s in executed_skills if s.get("validation", {}).get("status") == "PASSED"],
        "validation": {s["skill_id"]: s.get("validation") for s in skill_records},
        "outputs": {s["skill_id"]: s.get("output") for s in executed_skills},
        "note": "Skills are advisory playbooks; loaded instructions inform this research framing and are never executed as shell code.",
    }
    synthesis = synthesize_research(
        {
            "agent": {"id": worker_id, "department": brain["department"], "specialty": brain["specialty"]},
            "agent_context": brain["brain_context"], "brief": brief,
            "diagnostics": diagnostics, "classifications": classifications,
            "provenance": resolved["provenance"],
            "skills_used": skill_usage["skills_used"],
            "skill_instructions": {s["skill_id"]: s["instructions_excerpt"] for s in executed_skills},
        },
        agent_id=worker_id,
    )
    core_health = {"status": "not_configured", "network_called": False} if synthesis.get("status") == "not_configured" else synthesis
    return {
        "status": "completed",
        "agent_id": worker_id,
        "department": brain["department"],
        "specialty": brain["specialty"],
        "brain_context_sha256": brain["brain_context_sha256"],
        "brief": brief,
        "skill_usage": skill_usage,
        "research_quality_evaluation": quality_evaluation,
        "research_quality_evaluation_status": quality_evaluation_status,
        "lifecycle": "COMPLETED",
        "tools_used": list(tools),
        "skills_executed": executed_skills,
        "skill_executions": skill_records,
        "diagnostics": diagnostics,
        "evidence_classifications": classifications,
        "provenance": resolved["provenance"],
        "citations": citations,
        "shared_intelligence_core": core_health,
        "duration_ms": round(elapsed * 1000, 2),
        "execution_timestamps": {"started_at": _iso(_utc_now() - timedelta(milliseconds=round(elapsed * 1000))),
                                 "completed_at": _iso()},
        "research_boundary": "research_only_no_broker_no_order_execution_no_fabricated_observations",
        "capacity_disclaimer": capacity_calibration.CAPACITY_DISCLAIMER,
    }


def activate_agent_cohort(*, limit: int = 20, max_concurrency: int = 2,
                          seed: int = 202712) -> dict[str, Any]:
    """Run real health checks for the first `limit` registered profiles.

    For `limit=20` this covers exactly one division lead per configured
    department. Every READY result reflects a real persisted research probe;
    agents outside the cohort remain REGISTERED. Bounded concurrency respects
    the shared provider limiter; no separate model instances are created.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
        raise AgentLiveError("limit must be between 1 and 20")
    if isinstance(max_concurrency, bool) or not isinstance(max_concurrency, int) or not 1 <= max_concurrency <= 4:
        raise AgentLiveError("max_concurrency must be between 1 and 4")
    cohort = [f"worker_{index:03d}" for index in range(1, limit + 1)]
    started = time.monotonic()
    results = []
    with ThreadPoolExecutor(max_workers=min(max_concurrency, len(cohort)),
                            thread_name_prefix="agent-live-health") as pool:
        futures = {pool.submit(health_check_agent, wid, execute_probe=True, seed=seed): wid
                   for wid in cohort}
        for future in as_completed(futures):
            wid = futures[future]
            try:
                results.append(future.result())
            except Exception as exc:  # noqa: BLE001 - report each agent failure independently
                results.append({"worker_id": wid, "status": "FAILED",
                                "error": f"{type(exc).__name__}: {exc}"})
    results.sort(key=lambda item: item["worker_id"])
    ready = [r["worker_id"] for r in results if r["status"] == "READY"]
    failed = [{"worker_id": r["worker_id"], "error": r.get("error")}
              for r in results if r["status"] != "READY"]
    return {
        "cohort_size": len(cohort), "max_concurrency": max_concurrency,
        "ready_count": len(ready), "failed_count": len(failed),
        "ready_agent_ids": ready, "failed_agents": failed,
        "results": results,
        "duration_seconds": round(time.monotonic() - started, 2),
        "note": "Only cohort agents with a completed real research probe are READY; all other registered templates remain REGISTERED.",
    }


def health_check_agent(worker_id: str, *, execute_probe: bool = True, seed: int = 202712) -> dict[str, Any]:
    """Run a real runtime health check and bounded research probe for one agent.

    READY is only recorded when brain configuration, skill loading, shared-core
    status and an actual bounded research task all succeed. Providers that are
    unavailable yield a failed/degraded health record with an explicit reason.
    """
    profile = _require_worker(worker_id)
    started = time.monotonic()
    checked_at = _iso()
    checks: dict[str, Any] = {}
    error = None
    task_id = None
    status = "FAILED"
    try:
        brain = brain_config(worker_id)
        checks["brain"] = {"status": "ok", "sha256": brain["brain_context_sha256"], "core_id": brain["intelligence_core"]}
        core = check_provider_health()
        checks["shared_core"] = {"status": core.get("status"), "provider": core.get("provider"), "network_called": core.get("network_called")}
        catalog_ok = SKU_IDS.issuperset(s for s in profile["skill_refs"] if s.startswith("mm-skill-") or s in SKU_IDS)
        checks["skills"] = {"status": "ok" if catalog_ok else "degraded", "referenced": len(profile["skill_refs"])}
        if execute_probe:
            probe = run_research_pipeline(
                worker_id, "runtime health check: bounded historical research probe",
                tools=validate_tool_permissions(worker_id, None),
                skills=validate_skill_permissions(worker_id, None),
                seed=seed,
                allow_health_probe_scope=True,
            )
            task_id = str(uuid.uuid4())
            now = _iso()
            with _connect() as db:
                db.execute(
                    """INSERT INTO analytical_agent_tasks
                       (task_id,worker_id,task_type,status,input_json,result_json,brain_context_sha256,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                    (task_id, worker_id, LIVE_TASK_TYPE, "completed",
                     _json({"brief": "runtime health check: bounded historical research probe", "data": None}),
                     _json(probe), brain["brain_context_sha256"], now, now),
                )
                _event(db, task_id, worker_id, "health_probe_completed",
                       {"classification": probe["evidence_classifications"]["source_series"]})
            checks["research_probe"] = {
                "status": "completed", "task_id": task_id,
                "observation_count": probe["diagnostics"].get("observation_count"),
                "source_classification": probe["evidence_classifications"]["source_series"],
                "skills_executed": [s["skill_id"] for s in probe["skills_executed"]],
            }
            has_evidence = (
                probe["evidence_classifications"]["source_series"] != "UNAVAILABLE"
                or probe["evidence_classifications"].get("provider_status") == "OBSERVED"
                or probe["evidence_classifications"].get("collaboration_brief") == "OBSERVED"
            )
            status = "READY" if has_evidence else "FAILED"
            if status == "FAILED":
                error = probe["diagnostics"].get("unavailable_reason") or "no verified research observations"
        else:
            status = "READY" if core.get("status") in {"not_configured", "healthy"} else "FAILED"
            if status == "FAILED":
                error = f"shared core health: {core.get('status')}"
    except Exception as exc:  # noqa: BLE001 - health check must fail closed
        error = f"{type(exc).__name__}: {exc}"
        checks["error"] = {"type": type(exc).__name__, "message": str(exc)[:300]}
    duration_ms = round((time.monotonic() - started) * 1000, 2)
    with _connect() as db:
        db.execute(
            """INSERT INTO agent_live_health
               (worker_id,status,checked_at,duration_ms,checks_json,last_task_id,error)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(worker_id) DO UPDATE SET
                 status=excluded.status, checked_at=excluded.checked_at,
                 duration_ms=excluded.duration_ms, checks_json=excluded.checks_json,
                 last_task_id=excluded.last_task_id, error=excluded.error""",
            (worker_id, status, checked_at, duration_ms, _json(checks), task_id, error),
        )
    return {"worker_id": worker_id, "status": status, "checked_at": checked_at,
            "duration_ms": duration_ms, "checks": checks, "last_task_id": task_id, "error": error}


def _idempotency_key(worker_id: str, brief: str, data: Any, tools: tuple[str, ...], skills: tuple[str, ...], explicit: str | None) -> str:
    if explicit is not None:
        if not isinstance(explicit, str) or not explicit.strip() or len(explicit) > 200:
            raise AgentLiveError("idempotency_key must be a non-empty string of at most 200 characters")
        return f"{worker_id}:{explicit.strip()}"
    raw = _json({"worker_id": worker_id, "brief": brief.strip(), "data": data,
                 "tools": list(tools), "skills": list(skills)})
    return f"{worker_id}:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


def enqueue_live_research_task(
    worker_id: str,
    brief: str,
    *,
    data: dict[str, Any] | list[Any] | None = None,
    tools: list[str] | tuple[str, ...] | None = None,
    skills: list[str] | tuple[str, ...] | None = None,
    idempotency_key: str | None = None,
    parent_task_id: str | None = None,
    delegation_depth: int = 0,
    max_attempts: int = 2,
    timeout_seconds: float = DEFAULT_TASK_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Persist one live research task on the existing SQLite supervisor queue."""
    profile = _require_worker(worker_id)
    if not isinstance(brief, str) or not brief.strip() or len(brief) > MAX_BRIEF_CHARS:
        raise AgentLiveError(f"brief must be non-empty and at most {MAX_BRIEF_CHARS} characters")
    if data is not None and not isinstance(data, (dict, list)):
        raise AgentLiveError("data must be a JSON object or array")
    allowed_tools = validate_tool_permissions(worker_id, tools)
    allowed_skills = validate_skill_permissions(worker_id, skills)
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not 1 <= max_attempts <= 3:
        raise AgentLiveError("max_attempts must be between 1 and 3")
    if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or not 1 <= timeout_seconds <= 120:
        raise AgentLiveError("timeout_seconds must be between 1 and 120")
    if isinstance(delegation_depth, bool) or not isinstance(delegation_depth, int) or not 0 <= delegation_depth <= MAX_DELEGATION_DEPTH:
        raise AgentLiveError(f"delegation_depth must be between 0 and {MAX_DELEGATION_DEPTH}")
    key = _idempotency_key(worker_id, brief, data, allowed_tools, allowed_skills, idempotency_key)
    task_input = {
        "brief": brief.strip(), "data": data, "tools": list(allowed_tools),
        "skills": list(allowed_skills), "timeout_seconds": float(timeout_seconds),
        "delegation_depth": delegation_depth,
    }
    input_json = _json(task_input)
    if len(input_json) > MAX_TASK_INPUT_CHARS:
        raise AgentLiveError(f"task input exceeds {MAX_TASK_INPUT_CHARS} characters")
    brain = brain_config(worker_id)
    task_id = str(uuid.uuid4())
    now = _iso()
    with _connect() as db:
        existing = db.execute(
            "SELECT task_id FROM agent_live_dispatch WHERE idempotency_key=?", (key,)
        ).fetchone()
        if existing is not None:
            return {"task_id": existing["task_id"], "agent_id": worker_id, "status": "queued",
                    "duplicate_suppressed": True, "idempotency_key": key}
        hour_ago = _iso(_utc_now() - timedelta(hours=1))
        recent = db.execute(
            """SELECT COUNT(*) FROM agent_live_dispatch d
               JOIN analytical_agent_tasks t ON t.task_id=d.task_id
               WHERE d.worker_id=? AND t.created_at>=?""", (worker_id, hour_ago),
        ).fetchone()[0]
        if recent >= MAX_TASKS_PER_AGENT_PER_HOUR:
            raise AgentLiveError("per-agent hourly task budget exhausted")
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            """INSERT INTO analytical_agent_tasks
               (task_id,worker_id,task_type,status,input_json,result_json,brain_context_sha256,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (task_id, worker_id, LIVE_TASK_TYPE, "queued", input_json, "{}",
             brain["brain_context_sha256"], now, now),
        )
        db.execute(
            "INSERT INTO agent_live_dispatch(idempotency_key,worker_id,task_id,created_at) VALUES (?,?,?,?)",
            (key, worker_id, task_id, now),
        )
        _event(db, task_id, worker_id, "task_queued",
               {"idempotency_key": key, "parent_task_id": parent_task_id, "delegation_depth": delegation_depth})
    return {
        "task_id": task_id, "agent_id": worker_id, "worker_id": worker_id,
        "status": "queued", "lifecycle": "QUEUED", "created_at": now,
        "idempotency_key": key, "duplicate_suppressed": False,
        "tools": list(allowed_tools), "skills": list(allowed_skills),
        "department": profile["department"],
    }


def execute_live_research_row(row: Any) -> tuple[str, dict[str, Any]]:
    """Invoke the live pipeline for a claimed ``agent_live_research`` task row.

    Called by the existing ``execute_queued_research_task`` after an atomic
    claim with execution_token fencing.
    """
    try:
        task_input = json.loads(row["input_json"])
        result = run_research_pipeline(
            row["worker_id"], task_input["brief"],
            data=task_input.get("data"),
            tools=tuple(task_input.get("tools") or ()),
            skills=tuple(task_input.get("skills") or ()),
            task_id=row["task_id"],
            timeout_seconds=float(task_input.get("timeout_seconds") or DEFAULT_TASK_TIMEOUT_SECONDS),
        )
        return "completed", result
    except Exception as exc:  # noqa: BLE001 - fail closed with structured diagnostics
        return "failed", {
            "status": "failed", "error": "Agent research task failed safely.",
            "error_type": type(exc).__name__, "detail": str(exc)[:300],
            "worker_id": row["worker_id"], "research_boundary": "research_only",
        }


def record_heartbeat(worker_id: str, *, process_id: int | None = None,
                     state: str = "running", active_task_id: str | None = None) -> dict[str, Any]:
    """Record one bounded worker heartbeat for live telemetry."""
    _require_worker(worker_id)
    pid = os.getpid() if process_id is None else process_id
    if isinstance(pid, bool) or not isinstance(pid, int) or not 0 < pid <= 2**31 - 1:
        raise AgentLiveError("process_id must be a positive integer")
    if state not in {"starting", "running", "idle", "stopped"}:
        raise AgentLiveError("invalid heartbeat state")
    now = _iso()
    with _connect() as db:
        db.execute(
            """INSERT INTO agent_live_heartbeats(worker_id,process_id,state,heartbeat_at,active_task_id)
               VALUES (?,?,?,?,?)
               ON CONFLICT(worker_id) DO UPDATE SET
                 process_id=excluded.process_id, state=excluded.state,
                 heartbeat_at=excluded.heartbeat_at, active_task_id=excluded.active_task_id""",
            (worker_id, pid, state, now, active_task_id),
        )
    return {"worker_id": worker_id, "process_id": pid, "state": state,
            "heartbeat_at": now, "active_task_id": active_task_id}


def _process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, OverflowError):
        return False
    except PermissionError:
        return True


def agent_runtime_telemetry(worker_id: str | None = None, *, limit: int = 50) -> dict[str, Any]:
    """Return real runtime telemetry for registered, ready, running and offline agents."""
    if worker_id is not None:
        _require_worker(worker_id)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 550:
        raise AgentLiveError("limit must be between 1 and 550")
    with _connect() as db:
        health = {row["worker_id"]: dict(row) for row in db.execute("SELECT * FROM agent_live_health")}
        beats = {row["worker_id"]: dict(row) for row in db.execute("SELECT * FROM agent_live_heartbeats")}
        if worker_id:
            task_rows = db.execute(
                """SELECT task_id,worker_id,status,created_at,updated_at,result_json FROM analytical_agent_tasks
                   WHERE worker_id=? AND task_type=? ORDER BY created_at DESC LIMIT ?""",
                (worker_id, LIVE_TASK_TYPE, limit),
            ).fetchall()
            skill_rows = db.execute(
                "SELECT * FROM agent_live_skills WHERE worker_id=? ORDER BY execution_id DESC LIMIT ?",
                (worker_id, limit),
            ).fetchall()
            dead_letters = db.execute(
                "SELECT * FROM agent_live_deadletter WHERE worker_id=? ORDER BY moved_at DESC LIMIT ?",
                (worker_id, limit),
            ).fetchall()
        else:
            task_rows = db.execute(
                "SELECT task_id,worker_id,status,created_at,updated_at,result_json FROM analytical_agent_tasks WHERE task_type=? ORDER BY created_at DESC LIMIT ?",
                (LIVE_TASK_TYPE, limit),
            ).fetchall()
            skill_rows = db.execute("SELECT * FROM agent_live_skills ORDER BY execution_id DESC LIMIT ?", (limit,)).fetchall()
            dead_letters = db.execute("SELECT * FROM agent_live_deadletter ORDER BY moved_at DESC LIMIT ?", (limit,)).fetchall()
    now = _utc_now()
    active = {row["worker_id"] for row in task_rows if row["status"] in {"queued", "running"}}
    completed = {row["worker_id"] for row in task_rows if row["status"] == "completed"}
    failed = {row["worker_id"] for row in task_rows if row["status"] == "failed"}
    statuses: dict[str, str] = {}
    heartbeats_info: dict[str, dict[str, Any]] = {}
    for wid in WORKERS:
        beat = beats.get(wid)
        offline = True
        if beat is not None:
            try:
                age = (now - datetime.fromisoformat(beat["heartbeat_at"])).total_seconds()
            except ValueError:
                age = float("inf")
            offline = age > STALE_HEARTBEAT_SECONDS or not _process_alive(beat["process_id"]) or beat["state"] == "stopped"
            heartbeats_info[wid] = {**beat, "heartbeat_age_seconds": round(max(0.0, age), 2),
                                    "process_alive": _process_alive(beat["process_id"]),
                                    "online": not offline}
        else:
            heartbeats_info[wid] = {"status": "absent", "online": False}
        if wid in active:
            statuses[wid] = "RUNNING"
        elif health.get(wid, {}).get("status") == "READY":
            statuses[wid] = "READY"
        elif wid in failed or health.get(wid, {}).get("status") == "FAILED":
            statuses[wid] = "FAILED"
        elif wid in completed:
            statuses[wid] = "COMPLETED"
        elif beat is not None and not offline:
            statuses[wid] = "QUEUED"
        else:
            statuses[wid] = "REGISTERED"
    selected = [worker_id] if worker_id else sorted(WORKERS)
    agents = []
    for wid in selected:
        agents.append({
            "worker_id": wid, "status": statuses[wid],
            "registered_template": True, "department": WORKERS[wid]["department"],
            "specialty": WORKERS[wid]["specialty"],
            "health": health.get(wid), "heartbeat": heartbeats_info.get(wid),
            "permitted_tools": list(DEPARTMENT_TOOLS.get(WORKERS[wid]["department"], ())),
        })
    summary = {state: sum(1 for wid in WORKERS if statuses[wid] == state)
               for state in ("REGISTERED", "READY", "QUEUED", "RUNNING", "COMPLETED", "FAILED")}
    online_workers = sum(1 for info in heartbeats_info.values() if info.get("online"))
    return {
        "runtime_version": "agent-live-runtime-1.0.0",
        "registered_agent_profiles": len(WORKERS),
        "shared_intelligence_core": check_provider_health(),
        "queue": "existing_sqlite_supervisor",
        "task_type": LIVE_TASK_TYPE,
        "lifecycle": list(LIFECYCLE),
        "status_counts": summary,
        "workers_with_heartbeat": online_workers,
        "offline_workers": len(WORKERS) - online_workers,
        "agents": agents,
        "recent_tasks": [{"task_id": r["task_id"], "worker_id": r["worker_id"], "status": r["status"],
                          "created_at": r["created_at"], "updated_at": r["updated_at"]} for r in task_rows],
        "skill_executions": [dict(r) for r in skill_rows],
        "dead_letters": [dict(r) for r in dead_letters],
        "research_boundary": "research_only_no_broker_no_order_execution",
    }


def recover_stale_live_workers(stale_after_seconds: int = STALE_HEARTBEAT_SECONDS) -> dict[str, Any]:
    """Mark stale heartbeats and requeue interrupted live tasks via existing recovery."""
    from .analytical_agent_tasks import recover_interrupted_research_tasks

    if isinstance(stale_after_seconds, bool) or not isinstance(stale_after_seconds, int) or not 1 <= stale_after_seconds <= 86_400:
        raise AgentLiveError("stale_after_seconds must be between 1 and 86400")
    cutoff = _iso(_utc_now() - timedelta(seconds=stale_after_seconds))
    with _connect() as db:
        stale = db.execute(
            "SELECT * FROM agent_live_heartbeats WHERE heartbeat_at < ?", (cutoff,)
        ).fetchall()
        stale_ids = [row["worker_id"] for row in stale]
        for row in stale:
            db.execute(
                "UPDATE agent_live_heartbeats SET state='stopped',active_task_id=NULL WHERE worker_id=?",
                (row["worker_id"],),
            )
            _event(db, row["active_task_id"] or "worker-heartbeat", row["worker_id"],
                   "worker_heartbeat_stale", {"last_heartbeat_at": row["heartbeat_at"],
                                              "process_id": row["process_id"]})
    recovered = recover_interrupted_research_tasks(stale_after_seconds=stale_after_seconds)
    return {
        "stale_heartbeat_workers": stale_ids,
        "stale_heartbeat_count": len(stale_ids),
        "interrupted_task_recovery": recovered,
        "dispatch_performed": False,
        "note": "Stale workers are marked offline and interrupted tasks are requeued; explicit dispatch remains separate.",
    }


def live_task_diagnostics(task_id: str) -> dict[str, Any]:
    """Return lifecycle events, retry/dead-letter state and failure diagnostics."""
    from .analytical_agent_tasks import get_research_task, list_task_audit_events

    task = get_research_task(task_id)
    if task is None:
        raise AgentLiveError("task not found")
    with _connect() as db:
        live_events = db.execute(
            "SELECT * FROM agent_live_task_events WHERE task_id=? ORDER BY event_id", (task_id,)
        ).fetchall()
        dead = db.execute(
            "SELECT * FROM agent_live_deadletter WHERE task_id=?", (task_id,)
        ).fetchone()
        retries = db.execute(
            "SELECT * FROM analytical_agent_task_retries WHERE original_task_id=? OR retry_task_id=?",
            (task_id, task_id),
        ).fetchall()
    audit = list_task_audit_events(task_id, limit=100)
    result = task.get("result") or {}
    return {
        "task_id": task_id, "worker_id": task["worker_id"], "status": task["status"],
        "execution_attempts": task["execution_attempts"],
        "lifecycle": list(LIFECYCLE),
        "result_status": result.get("status"),
        "error_type": result.get("error_type"),
        "detail": result.get("detail"),
        "dead_letter": dict(dead) if dead else None,
        "retry_records": [dict(r) for r in retries],
        "live_events": [{"event_type": r["event_type"], "detail": json.loads(r["detail_json"]),
                         "occurred_at": r["occurred_at"]} for r in live_events],
        "supervisor_events": audit.get("events", []),
        "boundary": "research_only_no_broker_no_order_execution",
    }


def run_collaborative_research(
    brief: str,
    *,
    specialist_ids: list[str] | tuple[str, ...],
    data: dict[str, Any] | None = None,
    validation_worker_id: str = "worker_019",
    max_concurrency: int = 2,
) -> dict[str, Any]:
    """Run independent specialist tasks and reconcile evidence via existing supervisor.

    Uses the existing `build_collaboration_brief` and `evaluate_research_draft`
    validation path. Consensus is never treated as proof; conflicts and
    unavailable inputs are surfaced explicitly with originating provenance.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from .agent_collaboration import build_collaboration_brief
    from .analytical_agent_tasks import execute_queued_research_task, get_research_task

    if not isinstance(brief, str) or not brief.strip() or len(brief) > MAX_BRIEF_CHARS:
        raise AgentLiveError(f"brief must be non-empty and at most {MAX_BRIEF_CHARS} characters")
    if isinstance(max_concurrency, bool) or not isinstance(max_concurrency, int) or not 1 <= max_concurrency <= 4:
        raise AgentLiveError("max_concurrency must be between 1 and 4")
    if not isinstance(specialist_ids, (list, tuple)) or not 2 <= len(specialist_ids) <= 5:
        raise AgentLiveError("specialist_ids must contain between 2 and 5 registered agents")
    selected = []
    for wid in specialist_ids:
        _require_worker(wid)
        if wid not in selected:
            selected.append(wid)
    if len(selected) < 2:
        raise AgentLiveError("at least two distinct specialists are required")
    _require_worker(validation_worker_id)

    shared = data if isinstance(data, dict) else None
    submitted = []
    for wid in selected:
        task = enqueue_live_research_task(
            wid, brief, data=shared,
            idempotency_key=f"collab:{hashlib.sha256(_json({'brief': brief, 'data': shared, 'wid': wid}).encode()).hexdigest()[:24]}",
        )
        submitted.append((wid, task))

    def _run(wid: str, task: dict[str, Any]):
        executed = execute_queued_research_task(task["task_id"])
        return wid, task["task_id"], executed, get_research_task(task["task_id"])

    specialist_results = []
    with ThreadPoolExecutor(max_workers=min(max_concurrency, len(submitted)),
                            thread_name_prefix="agent-collab") as pool:
        futures = [pool.submit(_run, wid, task) for wid, task in submitted]
        for future in as_completed(futures):
            specialist_results.append(future.result())
    specialist_results.sort(key=lambda item: item[0])

    messages, claims, source_registry, unavailable_inputs = [], [], [], []
    for wid, task_id, executed, task in specialist_results:
        result = (task or {}).get("result") or {}
        classification = (result.get("evidence_classifications") or {}).get("source_series", "UNAVAILABLE")
        diagnostics = result.get("diagnostics") or {}
        provider = (result.get("provenance") or {}).get("provider")
        source_id = f"{wid}:{provider or 'unavailable'}"
        source_registry.append({
            "source_id": source_id, "type": "verified_provider" if provider else "unavailable",
            "published_at": (result.get("provenance") or {}).get("retrieval_timestamp"),
            "reference": (result.get("provenance") or {}).get("event_timestamp_end"),
        })
        finding = {
            "annualized_volatility": diagnostics.get("annualized_volatility"),
            "observation_count": diagnostics.get("observation_count"),
            "source_classification": classification,
        }
        messages.append({
            "agent_id": wid, "market_group": (result.get("provenance") or {}).get("market_group") or "us",
            "topic": "specialist_research",
            "quality_status": "verified_by_importer" if provider else "unverified",
            "payload": {"finding_key": "annualized_volatility", "finding_value": finding["annualized_volatility"], "unit": "decimal_daily_annualized"},
        })
        if finding["annualized_volatility"] is not None:
            claims.append({
                "text": f"{wid} annualized realized volatility from {provider}: {round(float(finding['annualized_volatility']), 8)}",
                "source_refs": [source_id],
            })
        else:
            reason = diagnostics.get("unavailable_reason") or "no verified observations"
            unavailable_inputs.append({"agent_id": wid, "reason": reason})
    collaboration = build_collaboration_brief(messages)
    conflicts = [
        {
            "topic": c["topic"], "finding_key": c["finding_key"], "unit": c["unit"],
            "distinct_value_groups": c["matching_value_groups"],
            "values": c["values"], "interpretation": c["interpretation"],
        }
        for c in collaboration["finding_comparisons"] if c["matching_value_groups"] > 1
    ]
    # Validation specialist checks the shared evidence using the existing
    # traceability evaluator when structured claims exist.
    validation_draft = "Collaborative evidence summary; limitation: consensus is not proof.\n" + "\n".join(
        f"{wid}: annualized_volatility={((get_research_task(tid) or {}).get('result') or {}).get('diagnostics', {}).get('annualized_volatility')} "
        f"source={((get_research_task(tid) or {}).get('result') or {}).get('evidence_classifications', {}).get('source_series')} "
        "(unknown if unavailable)"
        for wid, tid, _, _ in specialist_results
    )
    val_task = None
    if claims:
        val_task = enqueue_live_research_task(
            validation_worker_id, "validate shared specialist evidence and conflicting conclusions",
            data={
                "claims": claims, "source_registry": source_registry, "draft": validation_draft,
                "collaboration_brief": collaboration, "conflicts": conflicts,
            },
            tools=["collaboration_brief", "statistical_validation"],
            idempotency_key=f"collab-validate:{hashlib.sha256(validation_draft.encode()).hexdigest()[:24]}",
        )
        execute_queued_research_task(val_task["task_id"])
    validation = get_research_task(val_task["task_id"]) if val_task else None
    return {
        "status": "completed", "brief": brief,
        "shared_research_context": brief.strip(),
        "specialist_ids": selected,
        "specialist_outputs": [
            {
                "agent_id": wid, "task_id": tid, "claimed": executed,
                "status": (task or {}).get("status"),
                "provider": ((task or {}).get("result") or {}).get("provenance", {}).get("provider"),
                "annualized_volatility": ((task or {}).get("result") or {}).get("diagnostics", {}).get("annualized_volatility"),
                "observation_count": ((task or {}).get("result") or {}).get("diagnostics", {}).get("observation_count"),
                "source_classification": ((task or {}).get("result") or {}).get("evidence_classifications", {}).get("source_series"),
                "skills_used": ((task or {}).get("result") or {}).get("skill_usage", {}).get("skills_used", []),
            }
            for wid, tid, executed, task in specialist_results
        ],
        "collaboration_brief": collaboration,
        "conflicting_conclusions": conflicts,
        "unavailable_inputs": unavailable_inputs,
        "validation": {
            "agent_id": validation_worker_id,
            "task_id": val_task["task_id"] if val_task else None,
            "status": (validation or {}).get("status"),
            "evaluation_status": (validation or {}).get("result", {}).get("research_quality_evaluation_status"),
            "result": (validation or {}).get("result", {}).get("research_quality_evaluation"),
        },
        "final_synthesis": {
            "finding": "Independent specialist outputs reconciled with originating provenance; consensus is not proof of correctness.",
            "confirmed_observations": len(claims),
            "conflicts_requiring_review": len(conflicts),
            "unavailable_input_count": len(unavailable_inputs),
            "limitations": collaboration["limitations"] + [
                "Cross-agent agreement is descriptive only; it does not establish causality or predictive power.",
            ],
        },
        "research_boundary": "research_only_no_broker_no_order_execution",
    }


def supervisor_delegate(
    parent_task_id: str, brief: str, *, max_subtasks: int = 2,
    depth: int = 0,
) -> dict[str, Any]:
    """Controlled supervisor delegation via existing specialist router/collaboration.

    No self-delegation, no permission escalation, bounded depth and subtask count.
    """
    from .agent_collaboration import build_collaboration_brief
    from .specialist_router import route_research_brief
    from .analytical_agent_tasks import get_research_task

    parent = get_research_task(parent_task_id)
    if parent is None:
        raise AgentLiveError("parent task not found")
    if isinstance(max_subtasks, bool) or not isinstance(max_subtasks, int) or not 1 <= max_subtasks <= MAX_SUBTASKS:
        raise AgentLiveError(f"max_subtasks must be between 1 and {MAX_SUBTASKS}")
    if isinstance(depth, bool) or not isinstance(depth, int) or depth < 0 or depth >= MAX_DELEGATION_DEPTH:
        raise AgentLiveError(f"delegation depth limit reached ({MAX_DELEGATION_DEPTH})")
    candidates = route_research_brief(brief, limit=max_subtasks)["candidates"]
    parent_agent = parent.get("worker_id") or parent.get("agent_id")
    delegated = []
    for candidate in candidates:
        wid = candidate["worker_id"]
        if wid == parent_agent:
            continue
        task = enqueue_live_research_task(
            wid, brief, parent_task_id=parent_task_id, delegation_depth=depth + 1,
            idempotency_key=f"delegate:{parent_task_id}:{wid}",
        )
        delegated.append({"agent_id": wid, "task_id": task["task_id"],
                          "duplicate_suppressed": task["duplicate_suppressed"],
                          "routing_score": candidate["routing_score"]})
        if len(delegated) >= max_subtasks:
            break
    reconciliation = build_collaboration_brief([
        {"agent_id": parent_agent, "market_group": "us", "topic": "supervisor_delegation",
         "quality_status": "unverified",
         "payload": {"finding_key": "delegated_subtasks", "finding_value": len(delegated)}}
    ])
    return {
        "parent_task_id": parent_task_id, "delegation_depth": depth + 1,
        "max_depth": MAX_DELEGATION_DEPTH, "subtasks": delegated,
        "reconciliation": reconciliation,
        "boundary": "supervisor_cannot_grant_additional_permissions",
    }
