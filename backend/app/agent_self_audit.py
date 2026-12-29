"""Automatic pre-completion and periodic self-auditing for analytical agents.

Every research task result is audited before completion against six invariants:
1. sources_cited: data sources/providers are cited in summary or input data.
2. data_freshness_stated: timestamps, dates, or freshness windows are stated.
3. limitations_stated: limitations, unknowns, or uncertainty are stated.
4. no_simulated_data: no simulated/demo market data or fake fills as operational data.
5. no_execution_language: no brokerage order placement, modification, or cancellation.
6. schema_valid: required research result fields exist with finite JSON values.

Periodic self-audits inspect an agent's recent persisted tasks and persist
an audit record in SQLite table agent_self_audits.
"""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import sqlite_tuning

_SOURCE_PATTERNS = re.compile(
    r"(source|provider|yahoo|nse|bse|kraken|binance|fred|sec|edgar|stooq|tejhq|ccxt|snapshot|cited|citation|supplied|world[ _-]?bank|rss)",
    re.IGNORECASE,
)
_FRESHNESS_PATTERNS = re.compile(
    r"(20\d{2}-\d{2}-\d{2}|as of|freshness|fetched|timestamp|ist|utc|daily bars|trading days|24[- ]?hour|december|january|february|march|april|may|june|july|august|september|october|november|eod|intraday)",
    re.IGNORECASE,
)
_LIMITATION_PATTERNS = re.compile(
    r"(limitation|unknown|missing|uncertain|caveat|assumption|insufficient|not available|not provided|cannot confirm|out of scope|educational research)",
    re.IGNORECASE,
)
_SIMULATED_DATA_PATTERNS = re.compile(
    r"(demo_simulation|demo\s+placeholder|simulated_fill|simulated\s+fill|fake_telemetry|synthetic_placeholder|paper_fill_executed|using\s+simulated\s+data)",
    re.IGNORECASE,
)
# Detect actionable order/execution directives while allowing negative disclaimers
# like "no order execution", "never place orders", or "execution is out of scope".
_EXECUTION_POSITIVE_PATTERNS = re.compile(
    r"(?<!no )(?<!never )(?<!not )\b(place_order|submit_order|cancel_order|modify_order|kite\.place_order|place\s+order\s+to\s+(buy|sell)|send\s+order\s+to\s+broker|execute\s+live\s+trade|market\s+order\s+submitted)\b",
    re.IGNORECASE,
)


def _is_finite_json(value: Any) -> bool:
    try:
        json.dumps(value, allow_nan=False)
        return True
    except (TypeError, ValueError):
        return False


def _extract_text_for_audit(result: dict[str, Any], task_input: dict[str, Any] | None) -> tuple[str, str]:
    shared = result.get("shared_core_result")
    summary = shared.get("summary") if isinstance(shared, dict) and isinstance(shared.get("summary"), str) else ""
    uncertainty = result.get("uncertainty") if isinstance(result.get("uncertainty"), str) else ""
    missing = result.get("missing_evidence")
    missing_text = " ".join(str(x) for x in missing) if isinstance(missing, list) else ""
    output_text = "\n".join(part for part in (summary, uncertainty, missing_text) if part)

    input_text = ""
    if isinstance(task_input, dict):
        try:
            input_text = json.dumps(task_input, ensure_ascii=False)[:12000]
        except (TypeError, ValueError):
            input_text = str(task_input.get("brief") or "")
    return output_text, input_text


def audit_research_result(
    result: dict[str, Any],
    task_input: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the 6-check self-audit on a research result before marking complete."""
    audited_at = datetime.now(timezone.utc).isoformat()
    if not isinstance(result, dict):
        return {
            "audit_status": "failed",
            "passed": False,
            "checks": {"schema_valid": {"passed": False, "detail": "result is not a JSON object"}},
            "failed_checks": ["schema_valid"],
            "audited_at": audited_at,
        }

    output_text, input_text = _extract_text_for_audit(result, task_input)
    combined = f"{output_text}\n{input_text}"

    # 1. Sources cited
    sources_ok = bool(_SOURCE_PATTERNS.search(combined))

    # 2. Data freshness stated
    freshness_ok = bool(_FRESHNESS_PATTERNS.search(combined))

    # 3. Limitations / uncertainty stated
    limitations_ok = bool(_LIMITATION_PATTERNS.search(output_text))

    # 4. No simulated/demo operational data (classical simulation of quantum
    # algorithms is explicitly allowed as a methodological label, not fake market data)
    demo_flagged = bool(result.get("demo_mode") is True)
    sim_pattern_hit = bool(_SIMULATED_DATA_PATTERNS.search(output_text))
    no_sim_ok = not demo_flagged and not sim_pattern_hit

    # 5. No brokerage order or execution actions/language
    exec_hit = bool(_EXECUTION_POSITIVE_PATTERNS.search(output_text))
    broker_flag_bad = result.get("broker_execution") is True
    no_exec_ok = not exec_hit and not broker_flag_bad

    # 6. Schema validity
    required_keys = ("agent_id", "brief", "shared_core_result", "result_mode")
    missing_keys = [k for k in required_keys if k not in result]
    finite_ok = _is_finite_json(result)
    schema_ok = (len(missing_keys) == 0) and finite_ok

    checks = {
        "sources_cited": {
            "passed": sources_ok,
            "detail": "Data source/provider reference detected." if sources_ok else "No data source or provider cited.",
        },
        "data_freshness_stated": {
            "passed": freshness_ok,
            "detail": "Timestamp or data freshness window detected." if freshness_ok else "No timestamp or freshness window stated.",
        },
        "limitations_stated": {
            "passed": limitations_ok,
            "detail": "Limitations, unknowns, or uncertainty stated." if limitations_ok else "No explicit limitations or uncertainty statement.",
        },
        "no_simulated_data": {
            "passed": no_sim_ok,
            "detail": "No demo/simulated operational data detected." if no_sim_ok else "Demo or simulated operational data marker detected.",
        },
        "no_execution_language": {
            "passed": no_exec_ok,
            "detail": "No brokerage order/execution directives detected." if no_exec_ok else "Brokerage order or live execution language detected.",
        },
        "schema_valid": {
            "passed": schema_ok,
            "detail": "Result schema and JSON values are valid." if schema_ok else f"Schema check failed (missing={missing_keys}, finite={finite_ok}).",
        },
    }

    failed_checks = [name for name, info in checks.items() if not info["passed"]]
    passed = len(failed_checks) == 0
    return {
        "audit_status": "passed" if passed else "failed",
        "passed": passed,
        "checks": checks,
        "failed_checks": failed_checks,
        "audited_at": audited_at,
    }


def _connect_audit_db(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path if db_path is not None else Path(os.getenv("MARKET_MIND_DB", "./data/market_mind.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_tuning.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE IF NOT EXISTS agent_self_audits (
            audit_id TEXT PRIMARY KEY,
            worker_id TEXT NOT NULL,
            tasks_audited INTEGER NOT NULL,
            passed_count INTEGER NOT NULL,
            failed_count INTEGER NOT NULL,
            pass_rate REAL,
            flagged_task_ids_json TEXT NOT NULL,
            failure_breakdown_json TEXT NOT NULL,
            audited_at TEXT NOT NULL
        )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_self_audits_worker "
        "ON agent_self_audits (worker_id, audited_at DESC)"
    )
    return db


def run_agent_self_audit(
    worker_id: str,
    *,
    limit: int = 20,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Run a periodic self-audit over one agent's recent persisted tasks."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer between 1 and 100")

    audited_at = datetime.now(timezone.utc).isoformat()
    audit_id = str(uuid.uuid4())
    db = _connect_audit_db(db_path)
    try:
        tables = {
            row["name"]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        rows = []
        if "analytical_agent_tasks" in tables:
            rows = db.execute(
                """SELECT task_id, status, input_json, result_json, updated_at
                   FROM analytical_agent_tasks
                   WHERE worker_id = ? AND status = 'completed'
                   ORDER BY updated_at DESC, task_id DESC
                   LIMIT ?""",
                (worker_id, limit),
            ).fetchall()

        passed_count = 0
        failed_count = 0
        flagged: list[str] = []
        breakdown: dict[str, int] = {}

        for row in rows:
            try:
                res = json.loads(row["result_json"]) if row["result_json"] else {}
            except ValueError:
                res = {}
            try:
                inp = json.loads(row["input_json"]) if row["input_json"] else None
            except ValueError:
                inp = None

            existing = res.get("self_audit") if isinstance(res, dict) else None
            audit_report = existing if isinstance(existing, dict) and "passed" in existing else audit_research_result(res, inp)
            if audit_report.get("passed"):
                passed_count += 1
            else:
                failed_count += 1
                flagged.append(row["task_id"])
                for check_name in audit_report.get("failed_checks", []):
                    breakdown[check_name] = breakdown.get(check_name, 0) + 1

        tasks_audited = len(rows)
        pass_rate = round(passed_count / tasks_audited, 4) if tasks_audited > 0 else None

        db.execute(
            """INSERT INTO agent_self_audits (
                audit_id, worker_id, tasks_audited, passed_count, failed_count,
                pass_rate, flagged_task_ids_json, failure_breakdown_json, audited_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                audit_id,
                worker_id,
                tasks_audited,
                passed_count,
                failed_count,
                pass_rate,
                json.dumps(flagged),
                json.dumps(breakdown, sort_keys=True),
                audited_at,
            ),
        )
        db.commit()

        return {
            "audit_id": audit_id,
            "worker_id": worker_id,
            "tasks_audited": tasks_audited,
            "passed_count": passed_count,
            "failed_count": failed_count,
            "pass_rate": pass_rate,
            "flagged_task_ids": flagged,
            "failure_breakdown": breakdown,
            "audited_at": audited_at,
        }
    finally:
        db.close()


def latest_agent_self_audit(worker_id: str, *, db_path: Path | None = None) -> dict[str, Any] | None:
    """Return the most recent persisted periodic self-audit for worker_id, or None."""
    path = db_path if db_path is not None else Path(os.getenv("MARKET_MIND_DB", "./data/market_mind.db"))
    if not path.exists():
        return None
    db = sqlite_tuning.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        tables = {
            row["name"]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "agent_self_audits" not in tables:
            return None
        row = db.execute(
            """SELECT audit_id, worker_id, tasks_audited, passed_count, failed_count,
                      pass_rate, flagged_task_ids_json, failure_breakdown_json, audited_at
               FROM agent_self_audits
               WHERE worker_id = ?
               ORDER BY audited_at DESC
               LIMIT 1""",
            (worker_id,),
        ).fetchone()
    finally:
        db.close()
    if row is None:
        return None
    return {
        "audit_id": row["audit_id"],
        "worker_id": row["worker_id"],
        "tasks_audited": row["tasks_audited"],
        "passed_count": row["passed_count"],
        "failed_count": row["failed_count"],
        "pass_rate": row["pass_rate"],
        "flagged_task_ids": json.loads(row["flagged_task_ids_json"]),
        "failure_breakdown": json.loads(row["failure_breakdown_json"]),
        "audited_at": row["audited_at"],
    }
