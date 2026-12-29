"""Operational telemetry reconciliation for the 550-agent roster.

Strictly separates static roster identities (550 deterministic template profiles
on the shared central intelligence core) from persisted operational runtime
telemetry (SQLite task, event, and supervisor-heartbeat records).

Design invariants (Issue #150 + live-agents hardening):
- Operational mode NEVER fabricates or randomly mutates market or agent metrics.
- Missing, stopped, or failed supervisor state fails closed as UNAVAILABLE;
  expired supervisor heartbeats fail closed as STALE.
- Tasks that finished without an LLM synthesis result explicitly surface their
  result status (e.g. provider_not_configured / completed_without_llm) instead
  of appearing as plain LLM success.
- Demo/simulation output is strictly opt-in via MARKET_MIND_ALLOW_DEMO_SIMULATION=1
  (default OFF) AND explicit caller opt-in (include_demo=True).
- Duplicate, malformed, or non-contiguous roster IDs are rejected loudly.
- Research-only: no broker execution, order routing, or wallet signing.
"""
from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import sqlite_tuning
from .workers import list_workers

EXPECTED_ROSTER_COUNT = 550
DEMO_SIMULATION_ENV_VAR = "MARKET_MIND_ALLOW_DEMO_SIMULATION"
DEMO_DISCLOSURE = (
    "DEMO SIMULATION (OPT-IN ONLY) — Not live operational telemetry. "
    "Values are deterministic placeholder fixtures; no live broker or autonomous agent activity."
)
_TRUTHY = {"1", "true", "yes", "on"}
_SUMMARY_EXCERPT_CHARS = 240


def is_demo_simulation_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Return True only when demo/simulation mode is explicitly opted in."""
    source = os.environ if env is None else env
    raw = source.get(DEMO_SIMULATION_ENV_VAR, "")
    return isinstance(raw, str) and raw.strip().lower() in _TRUTHY


def validate_roster_identities(profiles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate 550 unique, contiguous, stable roster identities.

    Raises ValueError on duplicate IDs, malformed entries, or count mismatch.
    """
    if not isinstance(profiles, list):
        raise ValueError("roster_profiles_not_a_list")
    seen: set[str] = set()
    validated: list[dict[str, Any]] = []
    for item in profiles:
        if not isinstance(item, dict):
            raise ValueError("malformed_roster_profile")
        worker_id = item.get("id")
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("missing_agent_id")
        if worker_id in seen:
            raise ValueError(f"duplicate_agent_ids: {worker_id}")
        seen.add(worker_id)
        validated.append(item)
    if len(validated) != EXPECTED_ROSTER_COUNT:
        raise ValueError(
            f"agent_count_mismatch: expected {EXPECTED_ROSTER_COUNT}, got {len(validated)}"
        )
    expected_ids = [f"worker_{idx:03d}" for idx in range(1, EXPECTED_ROSTER_COUNT + 1)]
    actual_ids = [item["id"] for item in validated]
    if actual_ids != expected_ids:
        raise ValueError("agent_ids_not_contiguous_or_ordered")
    return validated


def _parse_task_result(task_status: str, raw_result_json: str | None) -> dict[str, Any]:
    """Extract non-secret LLM result status from a persisted task result_json."""
    parsed: dict[str, Any] | None = None
    if isinstance(raw_result_json, str) and raw_result_json.strip():
        try:
            candidate = json.loads(raw_result_json)
            if isinstance(candidate, dict):
                parsed = candidate
        except ValueError:
            parsed = None

    result_mode = parsed.get("result_mode") if parsed else None
    if not isinstance(result_mode, str):
        result_mode = None

    shared = parsed.get("shared_core_result") if parsed else None
    if not isinstance(shared, dict):
        shared = None

    synthesis_status = shared.get("status") if shared else None
    if not isinstance(synthesis_status, str):
        synthesis_status = None

    provider = shared.get("provider") if shared else None
    if not isinstance(provider, str) or provider == "none":
        provider = None

    model = shared.get("model") if shared else None
    if not isinstance(model, str) or not model.strip():
        model = None

    summary = shared.get("summary") if shared else None
    has_summary = isinstance(summary, str) and bool(summary.strip())
    llm_result_available = bool(
        task_status == "completed"
        and result_mode == "shared_core_synthesis"
        and synthesis_status == "completed"
        and has_summary
    )

    if task_status == "completed":
        if llm_result_available:
            latest_result_status = "completed_with_llm"
        elif synthesis_status in {"not_configured", "provider_not_configured"}:
            latest_result_status = "provider_not_configured"
        elif synthesis_status in {"provider_unavailable", "invalid_provider_response"}:
            latest_result_status = synthesis_status
        else:
            latest_result_status = "completed_without_llm"
    else:
        latest_result_status = task_status

    audit = parsed.get("self_audit") if parsed else None
    if isinstance(audit, dict) and "passed" in audit:
        latest_audit_status = "passed" if audit["passed"] else "failed"
        raw_failed = audit.get("failed_checks")
        latest_audit_failed_checks = [str(c) for c in raw_failed[:10]] if isinstance(raw_failed, list) else []
    else:
        latest_audit_status = "not_audited"
        latest_audit_failed_checks = []

    raw_skills = parsed.get("skills_used") if parsed else None
    latest_skills_used = [str(s) for s in raw_skills[:5]] if isinstance(raw_skills, list) else []

    return {
        "latest_result_status": latest_result_status,
        "latest_result_mode": result_mode,
        "llm_result_available": llm_result_available,
        "llm_provider": provider if llm_result_available else None,
        "llm_model": model if llm_result_available else None,
        "latest_summary_excerpt": (
            summary.strip()[:_SUMMARY_EXCERPT_CHARS] if llm_result_available and isinstance(summary, str) else None
        ),
        "latest_audit_status": latest_audit_status,
        "latest_audit_failed_checks": latest_audit_failed_checks,
        "latest_skills_used": latest_skills_used,
    }


def _evaluate_supervisor_heartbeat(
    hb_row: sqlite3.Row | None,
    now: datetime,
) -> dict[str, Any] | None:
    """Evaluate heartbeat freshness and state without relying on cross-container PID."""
    if hb_row is None:
        return None

    state = str(hb_row["state"] or "unknown").strip().lower()
    heartbeat_at = hb_row["heartbeat_at"]
    try:
        poll_interval = float(hb_row["poll_interval_seconds"])
    except (TypeError, ValueError):
        poll_interval = 2.0
    stale_after = max(15.0, poll_interval * 3.0 + 5.0)

    age_seconds: float | None = None
    if isinstance(heartbeat_at, str) and heartbeat_at.strip():
        try:
            parsed_dt = datetime.fromisoformat(heartbeat_at)
            if parsed_dt.tzinfo is None:
                parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)
            age_seconds = max(0.0, (now - parsed_dt).total_seconds())
        except ValueError:
            age_seconds = None

    if state == "failed":
        health = "failed"
    elif state == "stopped":
        health = "stopped"
    elif age_seconds is None or age_seconds > stale_after:
        health = "stale"
    elif state in {"running", "idle"}:
        health = "healthy"
    elif state == "starting":
        health = "starting"
    else:
        health = "unknown"

    return {
        "instance_id": hb_row["instance_id"],
        "process_id": hb_row["process_id"],
        "state": hb_row["state"],
        "health": health,
        "is_live": health in {"healthy", "starting"},
        "heartbeat_at": heartbeat_at,
        "heartbeat_age_seconds": round(age_seconds, 2) if age_seconds is not None else None,
        "stale_after_seconds": round(stale_after, 2),
        "poll_interval_seconds": hb_row["poll_interval_seconds"],
        "batch_size": hb_row["batch_size"],
        "max_concurrency": hb_row["max_concurrency"],
        "last_error_type": hb_row["last_error_type"],
    }


def _read_persisted_runtime_state(
    db_path: Path | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any] | None]:
    """Read persisted SQLite task and supervisor-heartbeat telemetry without fabricating rows."""
    path = db_path if db_path is not None else Path(os.getenv("MARKET_MIND_DB", "./data/market_mind.db"))
    if not path.exists():
        return {}, None

    current_time = now if now is not None else datetime.now(timezone.utc)
    db = sqlite_tuning.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        tables = {
            row["name"]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        per_agent: dict[str, dict[str, Any]] = {}
        if "analytical_agent_tasks" in tables:
            cols = {
                row["name"]
                for row in db.execute("PRAGMA table_info(analytical_agent_tasks)").fetchall()
            }
            has_result_json = "result_json" in cols
            query = (
                "SELECT worker_id, task_id, status, created_at, updated_at, result_json "
                "FROM analytical_agent_tasks "
                "ORDER BY updated_at DESC, created_at DESC, task_id DESC"
                if has_result_json
                else "SELECT worker_id, task_id, status, created_at, updated_at "
                "FROM analytical_agent_tasks "
                "ORDER BY updated_at DESC, created_at DESC, task_id DESC"
            )
            rows = db.execute(query).fetchall()
            for row in rows:
                wid = row["worker_id"]
                if wid not in per_agent:
                    result_meta = _parse_task_result(
                        row["status"],
                        row["result_json"] if has_result_json else None,
                    )
                    per_agent[wid] = {
                        "latest_task_id": row["task_id"],
                        "latest_task_status": row["status"],
                        "latest_event_at": row["updated_at"] or row["created_at"],
                        "task_count": 1,
                        "status_counts": {row["status"]: 1},
                        **result_meta,
                    }
                else:
                    entry = per_agent[wid]
                    entry["task_count"] += 1
                    st = row["status"]
                    entry["status_counts"][st] = entry["status_counts"].get(st, 0) + 1

        heartbeat: dict[str, Any] | None = None
        if "analytical_agent_supervisor_heartbeat" in tables:
            hb_row = db.execute(
                """
                SELECT instance_id, process_id, state, heartbeat_at,
                       poll_interval_seconds, batch_size, max_concurrency, last_error_type
                FROM analytical_agent_supervisor_heartbeat
                WHERE singleton_id = 1
                """
            ).fetchone()
            heartbeat = _evaluate_supervisor_heartbeat(hb_row, current_time)
        return per_agent, heartbeat
    finally:
        db.close()


def _roster_identity_view(worker: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": worker["id"],
        "name": worker["name"],
        "department": worker["department"],
        "specialty": worker["specialty"],
        "model": worker["model"],
        "memory_namespace": worker["memory_namespace"],
        "roster_kind": "template_identity_only",
    }


def reconcile_agent_telemetry(
    *,
    worker_id: str | None = None,
    department: str | None = None,
    limit: int = EXPECTED_ROSTER_COUNT,
    include_demo: bool = False,
    profiles: list[dict[str, Any]] | None = None,
    db_path: Path | None = None,
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Reconcile 550 stable roster identities against persisted operational telemetry.

    Operational mode (default) returns only persisted SQLite task/heartbeat records
    and marks missing or stopped runtime state UNAVAILABLE, and expired supervisor
    heartbeats STALE. No random mutation occurs.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= EXPECTED_ROSTER_COUNT:
        raise ValueError(f"limit must be an integer between 1 and {EXPECTED_ROSTER_COUNT}")

    validated = validate_roster_identities(list_workers() if profiles is None else profiles)
    by_id = {w["id"]: w for w in validated}
    if worker_id is not None and worker_id not in by_id:
        raise KeyError(f"Unknown worker_id: {worker_id}")

    current_time = now if now is not None else datetime.now(timezone.utc)
    retrieved_at = current_time.isoformat()

    if include_demo:
        if not is_demo_simulation_enabled(env):
            raise PermissionError(
                f"Demo simulation is disabled by default; set {DEMO_SIMULATION_ENV_VAR}=1 to opt in."
            )
        selected = [by_id[worker_id]] if worker_id is not None else validated
        if department:
            selected = [w for w in selected if w["department"] == department]
        selected = selected[:limit]
        items = [
            {
                "roster_identity": _roster_identity_view(w),
                "operational_telemetry": {
                    "status": "DEMO_SIMULATED",
                    "data_origin": "demo_simulation_opt_in",
                    "operational": False,
                    "demo_mode": True,
                    "disclosure": DEMO_DISCLOSURE,
                    "latest_task_id": None,
                    "latest_task_status": "demo_placeholder",
                    "latest_result_status": "demo_placeholder",
                    "llm_result_available": False,
                    "task_count": 0,
                    "latest_event_at": None,
                    "retrieved_at": retrieved_at,
                },
            }
            for w in selected
        ]
        return {
            "telemetry_status": "DEMO_SIMULATED",
            "supervisor_status": "demo_only",
            "data_origin": "demo_simulation_opt_in",
            "operational": False,
            "demo_mode": True,
            "disclosure": DEMO_DISCLOSURE,
            "research_only": True,
            "broker_execution": False,
            "randomized_mutation": False,
            "count": len(items),
            "agents": items,
            "supervisor_heartbeat": None,
            "reconciliation": {
                "expected_roster_count": EXPECTED_ROSTER_COUNT,
                "roster_count": len(validated),
                "unique_roster_ids": len(by_id),
                "persisted_task_agents": 0,
                "unmatched_db_agent_ids": [],
                "reconciled": True,
            },
            "provenance": {
                "source": "demo_simulation_opt_in",
                "retrieved_at": retrieved_at,
                "latest_event_at": None,
                "freshness": "demo_only",
            },
        }

    per_agent, heartbeat = _read_persisted_runtime_state(db_path=db_path, now=current_time)
    roster_ids = set(by_id.keys())
    unmatched_db_ids = sorted(set(per_agent.keys()) - roster_ids)
    matched_db_ids = sorted(set(per_agent.keys()) & roster_ids)

    event_timestamps = [
        per_agent[wid]["latest_event_at"]
        for wid in matched_db_ids
        if per_agent[wid].get("latest_event_at")
    ]
    if heartbeat and heartbeat.get("heartbeat_at"):
        event_timestamps.append(heartbeat["heartbeat_at"])
    latest_event_at = max(event_timestamps) if event_timestamps else None

    selected = [by_id[worker_id]] if worker_id is not None else validated
    if department:
        selected = [w for w in selected if w["department"] == department]
    selected = selected[:limit]

    items: list[dict[str, Any]] = []
    for worker in selected:
        wid = worker["id"]
        persisted = per_agent.get(wid)
        if persisted is not None:
            telemetry: dict[str, Any] = {
                "status": "AVAILABLE",
                "data_origin": "persisted_sqlite_tasks",
                "latest_task_id": persisted["latest_task_id"],
                "latest_task_status": persisted["latest_task_status"],
                "latest_result_status": persisted["latest_result_status"],
                "latest_result_mode": persisted["latest_result_mode"],
                "llm_result_available": persisted["llm_result_available"],
                "llm_provider": persisted["llm_provider"],
                "llm_model": persisted["llm_model"],
                "latest_summary_excerpt": persisted["latest_summary_excerpt"],
                "latest_audit_status": persisted["latest_audit_status"],
                "latest_audit_failed_checks": list(persisted["latest_audit_failed_checks"]),
                "latest_skills_used": list(persisted["latest_skills_used"]),
                "task_count": persisted["task_count"],
                "status_counts": dict(persisted["status_counts"]),
                "latest_event_at": persisted["latest_event_at"],
                "retrieved_at": retrieved_at,
            }
        else:
            telemetry = {
                "status": "UNAVAILABLE",
                "data_origin": "unavailable",
                "reason": "no_persisted_runtime_telemetry",
                "latest_task_id": None,
                "latest_task_status": None,
                "latest_result_status": None,
                "latest_result_mode": None,
                "llm_result_available": False,
                "llm_provider": None,
                "llm_model": None,
                "latest_summary_excerpt": None,
                "latest_audit_status": "not_audited",
                "latest_audit_failed_checks": [],
                "latest_skills_used": [],
                "task_count": 0,
                "status_counts": {},
                "latest_event_at": None,
                "retrieved_at": retrieved_at,
            }
        items.append({
            "roster_identity": _roster_identity_view(worker),
            "operational_telemetry": telemetry,
        })

    supervisor_status = heartbeat["health"] if heartbeat is not None else "not_started"
    supervisor_live = bool(heartbeat is not None and heartbeat.get("is_live"))
    if supervisor_live:
        overall_status = "AVAILABLE"
        data_origin = "persisted_sqlite_runtime"
        freshness = "live"
    elif supervisor_status == "stale":
        overall_status = "STALE"
        data_origin = "persisted_sqlite_runtime"
        freshness = "stale"
    else:
        overall_status = "UNAVAILABLE"
        data_origin = "persisted_sqlite_runtime" if (heartbeat is not None or matched_db_ids) else "unavailable"
        freshness = supervisor_status if heartbeat is not None else "unavailable"

    return {
        "telemetry_status": overall_status,
        "supervisor_status": supervisor_status,
        "data_origin": data_origin,
        "operational": True,
        "demo_mode": False,
        "demo_opt_in_env_var": DEMO_SIMULATION_ENV_VAR,
        "research_only": True,
        "broker_execution": False,
        "randomized_mutation": False,
        "count": len(items),
        "agents": items,
        "supervisor_heartbeat": heartbeat,
        "reconciliation": {
            "expected_roster_count": EXPECTED_ROSTER_COUNT,
            "roster_count": len(validated),
            "unique_roster_ids": len(by_id),
            "persisted_task_agents": len(matched_db_ids),
            "unmatched_db_agent_ids": unmatched_db_ids,
            "reconciled": len(unmatched_db_ids) == 0,
        },
        "provenance": {
            "source": "sqlite:analytical_agent_tasks+analytical_agent_supervisor_heartbeat",
            "retrieved_at": retrieved_at,
            "latest_event_at": latest_event_at,
            "freshness": freshness,
        },
    }
