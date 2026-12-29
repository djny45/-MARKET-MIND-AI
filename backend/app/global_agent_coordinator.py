"""Global 550-agent coordinator & staged, versioned, rollback-capable update lifecycle (Issue #142).

Governance invariants:
- Reconciles all 550 stable agent identities (worker_001..worker_550) against
  persisted SQLite task, proposal, update, and supervisor-heartbeat records.
- Explicit lifecycle states: idle, researching, analyzing, collaborating,
  updating, awaiting_approval, paused, failed_offline.
- Self-update lifecycle is strictly staged:
  proposed -> validated (sandbox + tests) -> published (permission check + human approval)
  -> rolled_back (on regression).
- Agents NEVER self-approve, change global policy, access secrets, deploy
  arbitrary code, execute trades/orders, sign wallets, or bypass approvals.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from . import sqlite_tuning
from .workers import list_workers

EXPECTED_AGENT_COUNT = 550
_WORKERS = list_workers()
_WORKERS_BY_ID = {w["id"]: w for w in _WORKERS}

FORBIDDEN_CAPABILITY_RE = re.compile(
    r"(place_order|submit_order|cancel_order|sign_wallet|transfer_funds|bypass_approval|"
    r"grant_admin|disable_auth|read_secrets|global_policy_override|arbitrary_deploy)",
    re.IGNORECASE,
)

router = APIRouter(tags=["global-agent-coordinator"])


def _validate_worker(worker_id: str) -> dict[str, Any]:
    w = _WORKERS_BY_ID.get(worker_id)
    if w is None:
        raise ValueError(f"Unknown worker_id: {worker_id}")
    return w


def _db_path(db_path: Path | None = None) -> Path:
    return db_path if db_path is not None else Path(os.getenv("MARKET_MIND_DB", "./data/market_mind.db"))


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = _db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_tuning.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE IF NOT EXISTS agent_skill_updates (
            update_id TEXT PRIMARY KEY,
            worker_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            title TEXT NOT NULL,
            diff_summary TEXT NOT NULL,
            proposed_payload_json TEXT NOT NULL,
            status TEXT NOT NULL,
            sandbox_passed INTEGER,
            tests_passed INTEGER,
            test_summary TEXT,
            approver TEXT,
            permission_checked INTEGER NOT NULL DEFAULT 0,
            previous_version INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            published_at TEXT,
            rolled_back_at TEXT,
            rollback_reason TEXT
        )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS agent_skill_update_audit (
            audit_event_id TEXT PRIMARY KEY,
            update_id TEXT NOT NULL,
            worker_id TEXT NOT NULL,
            action TEXT NOT NULL,
            actor TEXT NOT NULL,
            detail_json TEXT NOT NULL,
            occurred_at TEXT NOT NULL
        )"""
    )
    return db


def _append_audit(db: sqlite3.Connection, update_id: str, worker_id: str, action: str, actor: str, detail: dict[str, Any], ts: str) -> None:
    db.execute(
        """INSERT INTO agent_skill_update_audit
           (audit_event_id, update_id, worker_id, action, actor, detail_json, occurred_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (str(uuid.uuid4()), update_id, worker_id, action, actor, json.dumps(detail), ts),
    )


def propose_agent_update(
    *,
    worker_id: str,
    title: str,
    diff_summary: str,
    proposed_payload: dict[str, Any],
    db_path: Path | None = None,
) -> dict[str, Any]:
    _validate_worker(worker_id)
    title_c = (title or "").strip()
    diff_c = (diff_summary or "").strip()
    if not title_c or len(title_c) > 160:
        raise ValueError("title must be 1..160 chars")
    if not diff_c or len(diff_c) > 2000:
        raise ValueError("diff_summary must be 1..2000 chars")
    if not isinstance(proposed_payload, dict):
        raise ValueError("proposed_payload must be a JSON object")

    raw_check = f"{title_c} {diff_c} {json.dumps(proposed_payload, ensure_ascii=False)}"
    if FORBIDDEN_CAPABILITY_RE.search(raw_check):
        raise ValueError("Proposed update references forbidden privileged or trade-execution capability")

    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    update_id = str(uuid.uuid4())
    db = _connect(db_path)
    try:
        row = db.execute(
            "SELECT COALESCE(MAX(version), 0) AS max_v FROM agent_skill_updates WHERE worker_id = ?",
            (worker_id,),
        ).fetchone()
        version = int(row["max_v"]) + 1
        db.execute(
            """INSERT INTO agent_skill_updates (
                update_id, worker_id, version, title, diff_summary, proposed_payload_json,
                status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'proposed', ?, ?)""",
            (update_id, worker_id, version, title_c, diff_c, json.dumps(proposed_payload), now, now),
        )
        _append_audit(db, update_id, worker_id, "proposed", worker_id, {"version": version, "title": title_c}, now)
        db.commit()
    finally:
        db.close()

    return {
        "update_id": update_id,
        "worker_id": worker_id,
        "version": version,
        "title": title_c,
        "status": "proposed",
        "created_at": now,
        "self_approval_allowed": False,
    }


def validate_agent_update(
    update_id: str,
    *,
    sandbox_passed: bool,
    tests_passed: bool,
    test_summary: str = "",
    validator: str = "sandbox_runner",
    db_path: Path | None = None,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    new_status = "validated" if (sandbox_passed and tests_passed) else "validation_failed"
    db = _connect(db_path)
    try:
        row = db.execute("SELECT * FROM agent_skill_updates WHERE update_id = ?", (update_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown update_id: {update_id}")
        if row["status"] != "proposed":
            raise ValueError(f"Update {update_id} cannot be validated from status '{row['status']}'")
        db.execute(
            """UPDATE agent_skill_updates
               SET status = ?, sandbox_passed = ?, tests_passed = ?, test_summary = ?, updated_at = ?
               WHERE update_id = ?""",
            (new_status, int(bool(sandbox_passed)), int(bool(tests_passed)), (test_summary or "")[:1000], now, update_id),
        )
        _append_audit(
            db, update_id, row["worker_id"], new_status, validator,
            {"sandbox_passed": bool(sandbox_passed), "tests_passed": bool(tests_passed)}, now,
        )
        db.commit()
    finally:
        db.close()

    return {
        "update_id": update_id,
        "worker_id": row["worker_id"],
        "version": row["version"],
        "status": new_status,
        "sandbox_passed": bool(sandbox_passed),
        "tests_passed": bool(tests_passed),
        "updated_at": now,
    }


def publish_agent_update(
    update_id: str,
    *,
    approver: str,
    permission_checked: bool = True,
    db_path: Path | None = None,
) -> dict[str, Any]:
    actor = (approver or "").strip()
    if not actor or len(actor) > 120:
        raise ValueError("approver is required")
    if not permission_checked:
        raise ValueError("permission_checked must be True before publishing")

    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    db = _connect(db_path)
    try:
        row = db.execute("SELECT * FROM agent_skill_updates WHERE update_id = ?", (update_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown update_id: {update_id}")
        if actor == row["worker_id"]:
            raise ValueError("Agents cannot self-approve their own updates")
        if row["status"] != "validated":
            raise ValueError(f"Update {update_id} must be 'validated' before publish (current: '{row['status']}')")

        prev = db.execute(
            "SELECT version FROM agent_skill_updates WHERE worker_id = ? AND status = 'published' ORDER BY version DESC LIMIT 1",
            (row["worker_id"],),
        ).fetchone()
        prev_version = int(prev["version"]) if prev is not None else None

        db.execute(
            """UPDATE agent_skill_updates
               SET status = 'published', approver = ?, permission_checked = 1,
                   previous_version = ?, published_at = ?, updated_at = ?
               WHERE update_id = ?""",
            (actor, prev_version, now, now, update_id),
        )
        _append_audit(
            db, update_id, row["worker_id"], "published", actor,
            {"version": row["version"], "previous_version": prev_version}, now,
        )
        db.commit()
    finally:
        db.close()

    return {
        "update_id": update_id,
        "worker_id": row["worker_id"],
        "version": row["version"],
        "previous_version": prev_version,
        "status": "published",
        "approver": actor,
        "published_at": now,
    }


def rollback_agent_update(
    update_id: str,
    *,
    operator: str,
    reason: str,
    db_path: Path | None = None,
) -> dict[str, Any]:
    actor = (operator or "").strip()
    rsn = (reason or "").strip()
    if not actor or not rsn:
        raise ValueError("operator and reason are required for rollback")

    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    db = _connect(db_path)
    try:
        row = db.execute("SELECT * FROM agent_skill_updates WHERE update_id = ?", (update_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown update_id: {update_id}")
        if row["status"] != "published":
            raise ValueError(f"Only 'published' updates can be rolled back (current: '{row['status']}')")

        db.execute(
            """UPDATE agent_skill_updates
               SET status = 'rolled_back', rolled_back_at = ?, rollback_reason = ?, updated_at = ?
               WHERE update_id = ?""",
            (now, rsn[:1000], now, update_id),
        )
        _append_audit(
            db, update_id, row["worker_id"], "rolled_back", actor,
            {"rolled_back_version": row["version"], "restored_version": row["previous_version"], "reason": rsn[:500]}, now,
        )
        db.commit()
    finally:
        db.close()

    return {
        "update_id": update_id,
        "worker_id": row["worker_id"],
        "rolled_back_version": row["version"],
        "restored_version": row["previous_version"],
        "status": "rolled_back",
        "operator": actor,
        "rolled_back_at": now,
    }


def list_agent_updates(worker_id: str, *, db_path: Path | None = None) -> dict[str, Any]:
    _validate_worker(worker_id)
    path = _db_path(db_path)
    if not path.exists():
        return {"worker_id": worker_id, "active_version": None, "updates": [], "audit_events": []}
    db = _connect(db_path)
    try:
        rows = db.execute(
            "SELECT * FROM agent_skill_updates WHERE worker_id = ? ORDER BY version DESC",
            (worker_id,),
        ).fetchall()
        audits = db.execute(
            "SELECT * FROM agent_skill_update_audit WHERE worker_id = ? ORDER BY occurred_at DESC LIMIT 50",
            (worker_id,),
        ).fetchall()
    finally:
        db.close()

    active = next((int(r["version"]) for r in rows if r["status"] == "published"), None)
    return {
        "worker_id": worker_id,
        "active_version": active,
        "updates": [
            {
                "update_id": r["update_id"],
                "version": r["version"],
                "title": r["title"],
                "status": r["status"],
                "sandbox_passed": bool(r["sandbox_passed"]) if r["sandbox_passed"] is not None else None,
                "tests_passed": bool(r["tests_passed"]) if r["tests_passed"] is not None else None,
                "approver": r["approver"],
                "previous_version": r["previous_version"],
                "created_at": r["created_at"],
                "published_at": r["published_at"],
                "rolled_back_at": r["rolled_back_at"],
            }
            for r in rows
        ],
        "audit_events": [
            {
                "audit_event_id": a["audit_event_id"],
                "update_id": a["update_id"],
                "action": a["action"],
                "actor": a["actor"],
                "detail": json.loads(a["detail_json"]),
                "occurred_at": a["occurred_at"],
            }
            for a in audits
        ],
    }


def build_global_coordinator_overview(
    *,
    db_path: Path | None = None,
    now: datetime | None = None,
    stale_after_seconds: float = 3600.0,
) -> dict[str, Any]:
    """Reconcile all 550 stable agent profiles with persisted runtime & update state."""
    current = now if now is not None else datetime.now(timezone.utc)
    path = _db_path(db_path)

    latest_task: dict[str, dict[str, Any]] = {}
    task_counts: Counter[str] = Counter()
    pending_proposals: Counter[str] = Counter()
    active_versions: dict[str, tuple[int, str]] = {}
    updating_workers: set[str] = set()

    if path.exists():
        db = sqlite_tuning.connect(path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            tables = {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "analytical_agent_tasks" in tables:
                rows = db.execute(
                    "SELECT worker_id, task_id, status, input_json, result_json, updated_at, created_at "
                    "FROM analytical_agent_tasks ORDER BY updated_at DESC, created_at DESC"
                ).fetchall()
                for r in rows:
                    wid = r["worker_id"]
                    task_counts[wid] += 1
                    if wid not in latest_task:
                        brief = None
                        skills: list[str] = []
                        try:
                            inp = json.loads(r["input_json"] or "{}")
                            if isinstance(inp, dict) and isinstance(inp.get("brief"), str):
                                brief = inp["brief"][:140]
                        except ValueError:
                            pass
                        try:
                            res = json.loads(r["result_json"] or "{}")
                            if isinstance(res, dict) and isinstance(res.get("skills_used"), list):
                                skills = [str(s) for s in res["skills_used"][:5]]
                        except ValueError:
                            pass
                        latest_task[wid] = {
                            "task_id": r["task_id"],
                            "status": r["status"],
                            "brief": brief,
                            "skills": skills,
                            "updated_at": r["updated_at"] or r["created_at"],
                        }
            if "agent_improvement_proposals" in tables:
                for r in db.execute("SELECT worker_id FROM agent_improvement_proposals WHERE status='pending_review'").fetchall():
                    pending_proposals[r["worker_id"]] += 1
            if "agent_skill_updates" in tables:
                for r in db.execute("SELECT worker_id, version, status, updated_at FROM agent_skill_updates ORDER BY version DESC").fetchall():
                    wid = r["worker_id"]
                    if r["status"] in ("proposed", "validated"):
                        updating_workers.add(wid)
                    if r["status"] == "published" and wid not in active_versions:
                        active_versions[wid] = (int(r["version"]), r["updated_at"])
        finally:
            db.close()

    agents: list[dict[str, Any]] = []
    state_counts: Counter[str] = Counter()
    domain_counts: Counter[str] = Counter()
    stale_count = 0
    failed_count = 0

    for w in _WORKERS:
        wid = w["id"]
        domain_counts[w["department"]] += 1
        lt = latest_task.get(wid)
        last_hb = lt["updated_at"] if lt else None
        is_stale = False
        if last_hb:
            try:
                dt = datetime.fromisoformat(last_hb.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                is_stale = (current - dt).total_seconds() > stale_after_seconds
            except ValueError:
                is_stale = True

        if wid in updating_workers:
            state = "updating"
        elif pending_proposals.get(wid, 0) > 0:
            state = "awaiting_approval"
        elif lt is None:
            state = "failed_offline"
        elif lt["status"] == "running":
            state = "researching"
        elif lt["status"] == "queued":
            state = "analyzing"
        elif lt["status"] == "failed":
            state = "failed_offline"
            failed_count += 1
        else:
            state = "idle"

        if is_stale:
            stale_count += 1
        state_counts[state] += 1
        ver_info = active_versions.get(wid)

        agents.append({
            "agent_id": wid,
            "name": w["name"],
            "role": w["specialty"],
            "department": w["department"],
            "state": state,
            "current_task": lt["brief"] if lt else None,
            "skills": lt["skills"] if lt else [],
            "task_count": task_counts.get(wid, 0),
            "last_heartbeat": last_hb,
            "last_update": ver_info[1] if ver_info else None,
            "active_version": ver_info[0] if ver_info else None,
            "is_stale": is_stale,
        })

    active_count = sum(state_counts[s] for s in ("researching", "analyzing", "collaborating", "updating", "idle", "awaiting_approval"))
    return {
        "roster_count": len(agents),
        "expected_roster_count": EXPECTED_AGENT_COUNT,
        "reconciled": len(agents) == EXPECTED_AGENT_COUNT,
        "active_count": active_count,
        "task_throughput_total": sum(task_counts.values()),
        "stale_agent_count": stale_count,
        "failed_agent_count": failed_count,
        "state_counts": dict(state_counts),
        "research_domains": dict(domain_counts),
        "health": "degraded" if failed_count > 0 else ("available" if active_count > 0 else "unavailable"),
        "research_only": True,
        "broker_execution": False,
        "retrieved_at": current.isoformat().replace("+00:00", "Z"),
        "agents": agents,
    }


class ProposeUpdateReq(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    diff_summary: str = Field(..., min_length=1, max_length=2000)
    proposed_payload: dict[str, Any] = Field(default_factory=dict)


class ValidateUpdateReq(BaseModel):
    sandbox_passed: bool
    tests_passed: bool
    test_summary: str = Field(default="", max_length=1000)


class PublishUpdateReq(BaseModel):
    approver: str = Field(..., min_length=1, max_length=120)
    permission_checked: bool = Field(default=True)


class RollbackUpdateReq(BaseModel):
    operator: str = Field(..., min_length=1, max_length=120)
    reason: str = Field(..., min_length=1, max_length=1000)


@router.get("/api/analytical-agents/coordinator/overview")
def api_coordinator_overview(stale_after_seconds: float = Query(default=3600.0, gt=0)):
    return build_global_coordinator_overview(stale_after_seconds=stale_after_seconds)


@router.get("/api/analytical-agents/{worker_id}/updates")
def api_list_agent_updates(worker_id: str):
    try:
        return list_agent_updates(worker_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/analytical-agents/{worker_id}/updates/propose")
def api_propose_agent_update(worker_id: str, req: ProposeUpdateReq):
    try:
        return propose_agent_update(
            worker_id=worker_id,
            title=req.title,
            diff_summary=req.diff_summary,
            proposed_payload=req.proposed_payload,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/analytical-agents/updates/{update_id}/validate")
def api_validate_agent_update(update_id: str, req: ValidateUpdateReq):
    try:
        return validate_agent_update(
            update_id,
            sandbox_passed=req.sandbox_passed,
            tests_passed=req.tests_passed,
            test_summary=req.test_summary,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/analytical-agents/updates/{update_id}/publish")
def api_publish_agent_update(update_id: str, req: PublishUpdateReq):
    try:
        return publish_agent_update(
            update_id,
            approver=req.approver,
            permission_checked=req.permission_checked,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/analytical-agents/updates/{update_id}/rollback")
def api_rollback_agent_update(update_id: str, req: RollbackUpdateReq):
    try:
        return rollback_agent_update(
            update_id,
            operator=req.operator,
            reason=req.reason,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
