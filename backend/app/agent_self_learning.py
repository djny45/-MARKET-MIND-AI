"""Self-model introspection, real-data outcome scoring, calibration track record,
and human-reviewed lesson/adjustment proposals for analytical agents.

Strict governance invariants:
- Introspection (self-model) is built strictly from persisted SQLite records
  (tasks, audits, claims, proposals, supervisor heartbeat). Nothing is fabricated.
- Measurable claims (direction or level over a horizon) are scored ONLY against
  realized real market data from existing providers or verified supplied market
  observations. Unscorable claims are marked 'unscorable', never guessed.
- Agents can PROPOSE lessons or prompt/strategy adjustments from their scored
  or audited record. Proposals enter 'pending_review' and apply ONLY after
  explicit human approval via review_improvement_proposal(). No silent code
  or prompt self-modification ever occurs.
- Research-only: no brokerage order placement, modification, or cancellation.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import sqlite_tuning
from .agent_self_audit import latest_agent_self_audit
from .workers import list_workers

_WORKERS_BY_ID = {w["id"]: w for w in list_workers()}
_VALID_CLAIM_TYPES = frozenset({"direction", "level"})
_VALID_DIRECTIONS = frozenset({"up", "down", "flat"})
_VALID_DECISIONS = frozenset({"approved", "rejected"})


def _validate_worker(worker_id: str) -> dict[str, Any]:
    worker = _WORKERS_BY_ID.get(worker_id)
    if worker is None:
        raise ValueError(f"Unknown worker_id: {worker_id}")
    return worker


def _db_path(db_path: Path | None = None) -> Path:
    return db_path if db_path is not None else Path(os.getenv("MARKET_MIND_DB", "./data/market_mind.db"))


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = _db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_tuning.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE IF NOT EXISTS agent_research_claims (
            claim_id TEXT PRIMARY KEY,
            task_id TEXT,
            worker_id TEXT NOT NULL,
            department TEXT NOT NULL,
            symbol TEXT NOT NULL,
            claim_type TEXT NOT NULL,
            expected_direction TEXT,
            target_level REAL,
            baseline_price REAL,
            horizon_hours INTEGER NOT NULL,
            source_hint TEXT,
            created_at TEXT NOT NULL,
            evaluate_after TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            outcome_score REAL,
            realized_price REAL,
            realized_source TEXT,
            scored_at TEXT,
            scoring_note TEXT
        )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_claims_worker "
        "ON agent_research_claims (worker_id, status, evaluate_after)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_claims_dept "
        "ON agent_research_claims (department, status)"
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS agent_improvement_proposals (
            proposal_id TEXT PRIMARY KEY,
            worker_id TEXT NOT NULL,
            department TEXT NOT NULL,
            title TEXT NOT NULL,
            lesson_summary TEXT NOT NULL,
            proposed_adjustment TEXT NOT NULL,
            evidence_task_ids_json TEXT NOT NULL,
            track_record_snapshot_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending_review',
            created_at TEXT NOT NULL,
            reviewed_at TEXT,
            reviewer TEXT,
            review_note TEXT,
            applied_at TEXT
        )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_proposals_worker "
        "ON agent_improvement_proposals (worker_id, status, created_at DESC)"
    )
    return db


def register_research_claim(
    *,
    worker_id: str,
    symbol: str,
    claim_type: str,
    horizon_hours: int = 24,
    expected_direction: str | None = None,
    target_level: float | None = None,
    baseline_price: float | None = None,
    task_id: str | None = None,
    source_hint: str | None = None,
    created_at: datetime | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Persist a measurable research claim for future scoring against real market data."""
    worker = _validate_worker(worker_id)
    sym = (symbol or "").strip().upper()
    if not sym or len(sym) > 32:
        raise ValueError("symbol must be a non-empty string of at most 32 characters")
    ctype = (claim_type or "").strip().lower()
    if ctype not in _VALID_CLAIM_TYPES:
        raise ValueError("claim_type must be 'direction' or 'level'")
    if isinstance(horizon_hours, bool) or not isinstance(horizon_hours, int) or not 1 <= horizon_hours <= 24 * 365:
        raise ValueError("horizon_hours must be an integer between 1 and 8760")

    direction = None
    if ctype == "direction":
        direction = (expected_direction or "").strip().lower()
        if direction not in _VALID_DIRECTIONS:
            raise ValueError("expected_direction must be 'up', 'down', or 'flat' for direction claims")
    if ctype == "level":
        if target_level is None or isinstance(target_level, bool) or not math.isfinite(float(target_level)) or float(target_level) <= 0:
            raise ValueError("target_level must be a positive finite number for level claims")
        target_level = float(target_level)

    if baseline_price is not None:
        if isinstance(baseline_price, bool) or not math.isfinite(float(baseline_price)) or float(baseline_price) <= 0:
            raise ValueError("baseline_price must be a positive finite number when provided")
        baseline_price = float(baseline_price)

    now = created_at if created_at is not None else datetime.now(timezone.utc)
    eval_after = now + timedelta(hours=horizon_hours)
    claim_id = str(uuid.uuid4())

    db = _connect(db_path)
    try:
        db.execute(
            """INSERT INTO agent_research_claims (
                claim_id, task_id, worker_id, department, symbol, claim_type,
                expected_direction, target_level, baseline_price, horizon_hours,
                source_hint, created_at, evaluate_after, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')""",
            (
                claim_id, task_id, worker_id, worker["department"], sym, ctype,
                direction, target_level, baseline_price, horizon_hours,
                (source_hint or "").strip()[:120] or None,
                now.isoformat(), eval_after.isoformat(),
            ),
        )
        db.commit()
    finally:
        db.close()

    return {
        "claim_id": claim_id,
        "task_id": task_id,
        "worker_id": worker_id,
        "department": worker["department"],
        "symbol": sym,
        "claim_type": ctype,
        "expected_direction": direction,
        "target_level": target_level,
        "baseline_price": baseline_price,
        "horizon_hours": horizon_hours,
        "created_at": now.isoformat(),
        "evaluate_after": eval_after.isoformat(),
        "status": "pending",
    }


def _default_real_price_fetcher(symbol: str) -> tuple[float, str] | None:
    """Fetch a real latest close from existing read-only providers (never fabricated)."""
    try:
        from .yahoo_finance_adapter import fetch_yahoo_ohlcv
        res = fetch_yahoo_ohlcv(symbol, interval="1d", limit=5)
        bars = res.get("bars") if isinstance(res, dict) else None
        if isinstance(bars, list) and bars:
            close = bars[-1].get("close")
            if isinstance(close, (int, float)) and math.isfinite(close) and close > 0:
                return float(close), "yahoo_finance"
    except Exception:
        pass
    try:
        from .stooq_adapter import fetch_stooq_ohlcv
        res = fetch_stooq_ohlcv(symbol, limit=5)
        bars = res.get("bars") if isinstance(res, dict) else None
        if isinstance(bars, list) and bars:
            close = bars[-1].get("close")
            if isinstance(close, (int, float)) and math.isfinite(close) and close > 0:
                return float(close), "stooq"
    except Exception:
        pass
    return None


def score_pending_claims(
    *,
    worker_id: str | None = None,
    realized_prices: dict[str, dict[str, Any]] | None = None,
    price_fetcher: Callable[[str], tuple[float, str] | None] | None = None,
    now: datetime | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Score mature pending claims against realized real market data.

    - Claims whose evaluate_after > now stay 'pending' (time must pass).
    - Claims lacking baseline_price (for direction) or lacking a real realized
      price from providers/supplied verified observations are marked 'unscorable'.
    - Never fabricates outcomes.
    """
    if worker_id is not None:
        _validate_worker(worker_id)
    current = now if now is not None else datetime.now(timezone.utc)
    fetcher = price_fetcher if price_fetcher is not None else _default_real_price_fetcher
    supplied = {k.strip().upper(): v for k, v in (realized_prices or {}).items()}

    db = _connect(db_path)
    scored_items: list[dict[str, Any]] = []
    unscorable_items: list[dict[str, Any]] = []
    pending_count = 0
    try:
        if worker_id:
            rows = db.execute(
                "SELECT * FROM agent_research_claims WHERE status='pending' AND worker_id=? ORDER BY created_at",
                (worker_id,),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT * FROM agent_research_claims WHERE status='pending' ORDER BY created_at"
            ).fetchall()

        for row in rows:
            eval_dt = datetime.fromisoformat(row["evaluate_after"])
            if eval_dt.tzinfo is None:
                eval_dt = eval_dt.replace(tzinfo=timezone.utc)
            if current < eval_dt:
                pending_count += 1
                continue

            sym = row["symbol"]
            realized_price = None
            realized_source = None

            if sym in supplied and isinstance(supplied[sym], dict):
                p = supplied[sym].get("price")
                src = supplied[sym].get("source")
                if isinstance(p, (int, float)) and not isinstance(p, bool) and math.isfinite(p) and p > 0:
                    realized_price = float(p)
                    realized_source = str(src or "supplied_verified_observation").strip()[:120]
            else:
                fetched = fetcher(sym)
                if fetched is not None:
                    realized_price, realized_source = fetched

            if realized_price is None:
                note = "No realized real market price available from configured providers."
                db.execute(
                    """UPDATE agent_research_claims
                       SET status='unscorable', scored_at=?, scoring_note=?
                       WHERE claim_id=?""",
                    (current.isoformat(), note, row["claim_id"]),
                )
                unscorable_items.append({"claim_id": row["claim_id"], "symbol": sym, "reason": note})
                continue

            ctype = row["claim_type"]
            baseline = row["baseline_price"]
            score: float | None = None
            note = ""

            if ctype == "direction":
                if baseline is None or baseline <= 0:
                    note = "Direction claim missing positive baseline_price; marked unscorable."
                    db.execute(
                        """UPDATE agent_research_claims
                           SET status='unscorable', realized_price=?, realized_source=?, scored_at=?, scoring_note=?
                           WHERE claim_id=?""",
                        (realized_price, realized_source, current.isoformat(), note, row["claim_id"]),
                    )
                    unscorable_items.append({"claim_id": row["claim_id"], "symbol": sym, "reason": note})
                    continue
                pct_change = (realized_price - baseline) / baseline
                expected = row["expected_direction"]
                if expected == "up":
                    score = 1.0 if pct_change > 0.001 else 0.0
                elif expected == "down":
                    score = 1.0 if pct_change < -0.001 else 0.0
                else:
                    score = 1.0 if abs(pct_change) <= 0.005 else 0.0
                note = f"Realized change {pct_change:+.4%} vs expected '{expected}'."
            elif ctype == "level":
                target = row["target_level"]
                if target is None or target <= 0:
                    note = "Level claim missing target_level; marked unscorable."
                    db.execute(
                        """UPDATE agent_research_claims
                           SET status='unscorable', realized_price=?, realized_source=?, scored_at=?, scoring_note=?
                           WHERE claim_id=?""",
                        (realized_price, realized_source, current.isoformat(), note, row["claim_id"]),
                    )
                    unscorable_items.append({"claim_id": row["claim_id"], "symbol": sym, "reason": note})
                    continue
                rel_err = abs(realized_price - target) / target
                # Continuous bounded calibration score: 1.0 at exact match, decaying to 0 at >=5% error
                score = round(max(0.0, 1.0 - rel_err / 0.05), 4)
                note = f"Realized {realized_price} vs target {target} (rel_err={rel_err:.4%})."

            db.execute(
                """UPDATE agent_research_claims
                   SET status='scored', outcome_score=?, realized_price=?,
                       realized_source=?, scored_at=?, scoring_note=?
                   WHERE claim_id=?""",
                (score, realized_price, realized_source, current.isoformat(), note, row["claim_id"]),
            )
            scored_items.append({
                "claim_id": row["claim_id"],
                "worker_id": row["worker_id"],
                "symbol": sym,
                "outcome_score": score,
                "realized_price": realized_price,
                "realized_source": realized_source,
                "note": note,
            })

        db.commit()
    finally:
        db.close()

    return {
        "scored_count": len(scored_items),
        "unscorable_count": len(unscorable_items),
        "still_pending_count": pending_count,
        "scored": scored_items,
        "unscorable": unscorable_items,
        "evaluated_at": current.isoformat(),
    }


def get_track_record(
    *,
    worker_id: str | None = None,
    department: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Return persisted calibration and track record per agent and per department."""
    if worker_id is not None:
        _validate_worker(worker_id)
    path = _db_path(db_path)
    if not path.exists():
        return {
            "total_claims": 0,
            "scored_claims": 0,
            "pending_claims": 0,
            "unscorable_claims": 0,
            "calibration_score": None,
            "by_agent": {},
            "by_department": {},
            "note": "No persisted claims yet; calibration score remains null until real outcomes are scored.",
        }

    db = _connect(db_path)
    try:
        clauses = []
        params: list[Any] = []
        if worker_id:
            clauses.append("worker_id = ?")
            params.append(worker_id)
        if department:
            clauses.append("department = ?")
            params.append(department)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = db.execute(f"SELECT * FROM agent_research_claims {where}", params).fetchall()
    finally:
        db.close()

    by_agent: dict[str, dict[str, Any]] = {}
    by_dept: dict[str, dict[str, Any]] = {}
    all_scores: list[float] = []
    pending = 0
    unscorable = 0

    def _bucket(mapping: dict[str, dict[str, Any]], key: str) -> dict[str, Any]:
        if key not in mapping:
            mapping[key] = {
                "total_claims": 0,
                "scored_claims": 0,
                "pending_claims": 0,
                "unscorable_claims": 0,
                "_scores": [],
            }
        return mapping[key]

    for row in rows:
        a = _bucket(by_agent, row["worker_id"])
        d = _bucket(by_dept, row["department"])
        for b in (a, d):
            b["total_claims"] += 1
            if row["status"] == "scored" and row["outcome_score"] is not None:
                b["scored_claims"] += 1
                b["_scores"].append(float(row["outcome_score"]))
            elif row["status"] == "pending":
                b["pending_claims"] += 1
            else:
                b["unscorable_claims"] += 1
        if row["status"] == "scored" and row["outcome_score"] is not None:
            all_scores.append(float(row["outcome_score"]))
        elif row["status"] == "pending":
            pending += 1
        else:
            unscorable += 1

    for mapping in (by_agent, by_dept):
        for bucket in mapping.values():
            scores = bucket.pop("_scores")
            bucket["calibration_score"] = round(sum(scores) / len(scores), 4) if scores else None

    return {
        "total_claims": len(rows),
        "scored_claims": len(all_scores),
        "pending_claims": pending,
        "unscorable_claims": unscorable,
        "calibration_score": round(sum(all_scores) / len(all_scores), 4) if all_scores else None,
        "by_agent": by_agent,
        "by_department": by_dept,
    }


def create_improvement_proposal(
    *,
    worker_id: str,
    title: str,
    lesson_summary: str,
    proposed_adjustment: str,
    evidence_task_ids: list[str] | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Queue a lesson or prompt/strategy adjustment for explicit human approval."""
    worker = _validate_worker(worker_id)
    title_clean = (title or "").strip()
    lesson_clean = (lesson_summary or "").strip()
    adj_clean = (proposed_adjustment or "").strip()
    if not title_clean or len(title_clean) > 160:
        raise ValueError("title must be 1..160 characters")
    if not lesson_clean or len(lesson_clean) > 2000:
        raise ValueError("lesson_summary must be 1..2000 characters")
    if not adj_clean or len(adj_clean) > 2000:
        raise ValueError("proposed_adjustment must be 1..2000 characters")

    ev_ids = [str(x).strip()[:80] for x in (evidence_task_ids or []) if str(x).strip()][:20]
    track = get_track_record(worker_id=worker_id, db_path=db_path)
    proposal_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    db = _connect(db_path)
    try:
        db.execute(
            """INSERT INTO agent_improvement_proposals (
                proposal_id, worker_id, department, title, lesson_summary,
                proposed_adjustment, evidence_task_ids_json, track_record_snapshot_json,
                status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending_review', ?)""",
            (
                proposal_id, worker_id, worker["department"], title_clean, lesson_clean,
                adj_clean, json.dumps(ev_ids), json.dumps(track), now,
            ),
        )
        db.commit()
    finally:
        db.close()

    return {
        "proposal_id": proposal_id,
        "worker_id": worker_id,
        "department": worker["department"],
        "title": title_clean,
        "lesson_summary": lesson_clean,
        "proposed_adjustment": adj_clean,
        "evidence_task_ids": ev_ids,
        "status": "pending_review",
        "auto_apply": False,
        "requires_human_approval": True,
        "created_at": now,
    }


def list_improvement_proposals(
    *,
    worker_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """List persisted improvement proposals."""
    if worker_id is not None:
        _validate_worker(worker_id)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 200:
        raise ValueError("limit must be between 1 and 200")
    path = _db_path(db_path)
    if not path.exists():
        return []

    db = _connect(db_path)
    try:
        clauses = []
        params: list[Any] = []
        if worker_id:
            clauses.append("worker_id = ?")
            params.append(worker_id)
        if status:
            clauses.append("status = ?")
            params.append(status.strip().lower())
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)
        rows = db.execute(
            f"SELECT * FROM agent_improvement_proposals {where} ORDER BY created_at DESC LIMIT ?",
            params,
        ).fetchall()
    finally:
        db.close()

    return [
        {
            "proposal_id": r["proposal_id"],
            "worker_id": r["worker_id"],
            "department": r["department"],
            "title": r["title"],
            "lesson_summary": r["lesson_summary"],
            "proposed_adjustment": r["proposed_adjustment"],
            "evidence_task_ids": json.loads(r["evidence_task_ids_json"]),
            "status": r["status"],
            "created_at": r["created_at"],
            "reviewed_at": r["reviewed_at"],
            "reviewer": r["reviewer"],
            "review_note": r["review_note"],
            "applied_at": r["applied_at"],
            "auto_apply": False,
        }
        for r in rows
    ]


def review_improvement_proposal(
    proposal_id: str,
    *,
    decision: str,
    reviewer: str,
    review_note: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Explicit human approval or rejection of an agent improvement proposal."""
    dec = (decision or "").strip().lower()
    if dec not in _VALID_DECISIONS:
        raise ValueError("decision must be 'approved' or 'rejected'")
    rev = (reviewer or "").strip()
    if not rev or len(rev) > 120:
        raise ValueError("reviewer must be a non-empty string of at most 120 characters")
    note = (review_note or "").strip()[:1000]
    now = datetime.now(timezone.utc).isoformat()

    db = _connect(db_path)
    try:
        row = db.execute(
            "SELECT * FROM agent_improvement_proposals WHERE proposal_id = ?",
            (proposal_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown proposal_id: {proposal_id}")
        if row["status"] != "pending_review":
            raise ValueError(f"Proposal {proposal_id} is already '{row['status']}'")
        applied_at = now if dec == "approved" else None
        db.execute(
            """UPDATE agent_improvement_proposals
               SET status = ?, reviewed_at = ?, reviewer = ?, review_note = ?, applied_at = ?
               WHERE proposal_id = ? AND status = 'pending_review'""",
            (dec, now, rev, note, applied_at, proposal_id),
        )
        db.commit()
    finally:
        db.close()

    return {
        "proposal_id": proposal_id,
        "worker_id": row["worker_id"],
        "title": row["title"],
        "status": dec,
        "reviewed_at": now,
        "reviewer": rev,
        "review_note": note,
        "applied_at": applied_at,
        "code_modified": False,
        "effect": (
            "Approved advisory lesson will be included in this agent's research context."
            if dec == "approved"
            else "Proposal rejected and not applied."
        ),
    }


def get_approved_lessons(worker_id: str, *, limit: int = 5, db_path: Path | None = None) -> list[dict[str, str]]:
    """Return human-approved advisory lessons for an agent (read-only context)."""
    proposals = list_improvement_proposals(
        worker_id=worker_id, status="approved", limit=limit, db_path=db_path
    )
    return [
        {
            "proposal_id": p["proposal_id"],
            "title": p["title"],
            "proposed_adjustment": p["proposed_adjustment"],
            "approved_by": p["reviewer"] or "human_reviewer",
        }
        for p in proposals
    ]


def build_agent_self_model(
    worker_id: str,
    *,
    db_path: Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build an honest, persisted-data-only self-model (introspection) for one agent."""
    worker = _validate_worker(worker_id)
    current = now if now is not None else datetime.now(timezone.utc)
    path = _db_path(db_path)

    total_tasks = 0
    completed_tasks = 0
    failed_tasks = 0
    queued_tasks = 0
    running_tasks = 0
    llm_results = 0
    non_llm_results = 0
    audit_passed = 0
    audit_failed = 0
    latest_audit_status = "not_audited"
    latest_event_at: str | None = None
    latest_skills_used: list[str] = []
    latest_input_freshness: str | None = None

    if path.exists():
        db = sqlite_tuning.connect(path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            tables = {
                r["name"]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "analytical_agent_tasks" in tables:
                rows = db.execute(
                    """SELECT task_id, status, input_json, result_json, created_at, updated_at
                       FROM analytical_agent_tasks
                       WHERE worker_id = ?
                       ORDER BY updated_at DESC, created_at DESC, task_id DESC""",
                    (worker_id,),
                ).fetchall()
                total_tasks = len(rows)
                for idx, row in enumerate(rows):
                    st = row["status"]
                    if st == "completed":
                        completed_tasks += 1
                    elif st == "failed":
                        failed_tasks += 1
                    elif st == "queued":
                        queued_tasks += 1
                    elif st == "running":
                        running_tasks += 1

                    ev_ts = row["updated_at"] or row["created_at"]
                    if idx == 0 and ev_ts:
                        latest_event_at = ev_ts

                    parsed_res = None
                    if row["result_json"]:
                        try:
                            cand = json.loads(row["result_json"])
                            if isinstance(cand, dict):
                                parsed_res = cand
                        except ValueError:
                            parsed_res = None

                    if st == "completed" and parsed_res is not None:
                        shared = parsed_res.get("shared_core_result")
                        has_llm = bool(
                            parsed_res.get("result_mode") == "shared_core_synthesis"
                            and isinstance(shared, dict)
                            and shared.get("status") == "completed"
                            and isinstance(shared.get("summary"), str)
                            and shared.get("summary", "").strip()
                        )
                        if has_llm:
                            llm_results += 1
                        else:
                            non_llm_results += 1

                        audit = parsed_res.get("self_audit")
                        if isinstance(audit, dict) and "passed" in audit:
                            if audit["passed"]:
                                audit_passed += 1
                            else:
                                audit_failed += 1
                            if idx == 0:
                                latest_audit_status = "passed" if audit["passed"] else "failed"

                        if idx == 0 and isinstance(parsed_res.get("skills_used"), list):
                            latest_skills_used = [str(s) for s in parsed_res["skills_used"][:5]]

                    if idx == 0 and row["input_json"]:
                        try:
                            inp = json.loads(row["input_json"])
                            data = inp.get("data") if isinstance(inp, dict) else None
                            if isinstance(data, dict):
                                for key in ("fetched_at_ist", "fetched_at", "as_of", "timestamp", "date"):
                                    if isinstance(data.get(key), str) and data[key].strip():
                                        latest_input_freshness = data[key].strip()
                                        break
                        except ValueError:
                            pass
        finally:
            db.close()

    track = get_track_record(worker_id=worker_id, db_path=db_path)
    dept_track = get_track_record(department=worker["department"], db_path=db_path)
    proposals = list_improvement_proposals(worker_id=worker_id, limit=50, db_path=db_path)
    pending_proposals = sum(1 for p in proposals if p["status"] == "pending_review")
    approved_lessons = sum(1 for p in proposals if p["status"] == "approved")
    periodic_audit = latest_agent_self_audit(worker_id, db_path=db_path)

    audited_total = audit_passed + audit_failed
    audit_pass_rate = round(audit_passed / audited_total, 4) if audited_total > 0 else None

    if total_tasks == 0:
        health = "no_runtime_activity"
    elif failed_tasks > completed_tasks or (audit_pass_rate is not None and audit_pass_rate < 0.5):
        health = "degraded"
    elif llm_results > 0:
        health = "healthy"
    else:
        health = "limited_no_llm"

    latest_age_seconds: float | None = None
    if latest_event_at:
        try:
            dt = datetime.fromisoformat(latest_event_at)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            latest_age_seconds = round(max(0.0, (current - dt).total_seconds()), 2)
        except ValueError:
            latest_age_seconds = None

    missing_evidence: list[str] = []
    if total_tasks == 0:
        missing_evidence.append("no_persisted_tasks_executed")
    if llm_results == 0:
        missing_evidence.append("no_llm_synthesis_results_recorded")
    if track["scored_claims"] == 0:
        missing_evidence.append("no_realized_market_outcomes_scored_yet")
    if audited_total == 0 and periodic_audit is None:
        missing_evidence.append("no_completed_self_audit_yet")
    if latest_input_freshness is None:
        missing_evidence.append("latest_task_input_freshness_timestamp_unspecified")

    uncertainty_statement = (
        "This self-model is a deterministic summary of persisted SQLite task, audit, "
        "and scored-claim records for this worker profile on the shared intelligence core. "
        "It does not represent subjective consciousness, and claims cannot be calibrated "
        "until real market time passes and realized provider data is scored."
    )

    return {
        "agent_id": worker_id,
        "name": worker["name"],
        "department": worker["department"],
        "specialty": worker["specialty"],
        "health": health,
        "task_stats": {
            "total_tasks": total_tasks,
            "completed_tasks": completed_tasks,
            "failed_tasks": failed_tasks,
            "queued_tasks": queued_tasks,
            "running_tasks": running_tasks,
            "llm_results_count": llm_results,
            "non_llm_results_count": non_llm_results,
        },
        "audit_summary": {
            "audited_tasks": audited_total,
            "audit_passed": audit_passed,
            "audit_failed": audit_failed,
            "audit_pass_rate": audit_pass_rate,
            "latest_audit_status": latest_audit_status,
            "latest_periodic_audit": periodic_audit,
        },
        "track_record": {
            "total_claims": track["total_claims"],
            "scored_claims": track["scored_claims"],
            "pending_claims": track["pending_claims"],
            "unscorable_claims": track["unscorable_claims"],
            "calibration_score": track["calibration_score"],
            "department_calibration_score": dept_track["calibration_score"],
        },
        "data_freshness": {
            "latest_task_event_at": latest_event_at,
            "latest_task_age_seconds": latest_age_seconds,
            "latest_input_freshness": latest_input_freshness,
        },
        "skills": {
            "latest_skills_used": latest_skills_used,
        },
        "governance": {
            "pending_proposals_count": pending_proposals,
            "approved_lessons_count": approved_lessons,
            "auto_self_modification": False,
            "human_review_required": True,
        },
        "uncertainty_statement": uncertainty_statement,
        "missing_evidence": missing_evidence,
        "research_only": True,
        "broker_execution": False,
        "retrieved_at": current.isoformat(),
    }
