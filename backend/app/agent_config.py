"""Append-only versioned configuration records for registered workers.

Each version is an immutable, timestamped snapshot of one worker's
research configuration (prompt/skill/strategy references as data),
linked to the human-approved source that authorized it (an improvement
proposal, a skill promotion, a feedback cycle, or a manual review).
Records are stored in the existing ``MARKET_MIND_DB`` SQLite file beside
``worker_memory`` and are never updated or deleted by this module.

This is configuration *record-keeping*, not model training and not
automatic application: recording a version does not by itself change
runtime behaviour, prompts, code, or secrets. Stored content remains
data and is never executed.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import sqlite_tuning
from .workers import list_workers

_WORKER_IDS = {worker["id"] for worker in list_workers()}
_SOURCE_KINDS = {"improvement_proposal", "skill_promotion", "feedback_cycle", "manual_review"}


def _connect():
    path = Path(os.getenv("MARKET_MIND_DB", "./data/market_mind.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_tuning.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("""
        CREATE TABLE IF NOT EXISTS agent_config_versions (
            worker_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            config_json TEXT NOT NULL,
            source_kind TEXT NOT NULL,
            source_ref TEXT NOT NULL,
            actor TEXT NOT NULL,
            rationale TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (worker_id, version)
        )
    """)
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_config_versions_worker_time "
        "ON agent_config_versions(worker_id, created_at)"
    )
    return db


def _validate_worker(worker_id: str) -> str:
    if worker_id not in _WORKER_IDS:
        raise ValueError("worker_id must identify a registered worker template")
    return worker_id


def _encode_config(config: object) -> str:
    if not isinstance(config, dict):
        raise ValueError("config must be an object")
    try:
        encoded = json.dumps(config, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("config must be finite JSON data") from exc
    if len(encoded) > 12000:
        raise ValueError("config must not exceed 12000 characters")
    return encoded


def _validate_ref_fields(source_kind: str, source_ref: str, actor: str) -> None:
    if source_kind not in _SOURCE_KINDS:
        raise ValueError("source_kind is unsupported")
    if not isinstance(source_ref, str) or not source_ref.strip() or len(source_ref) > 300:
        raise ValueError("source_ref must be a non-empty string of at most 300 characters")
    if not isinstance(actor, str) or not actor.strip() or len(actor) > 120:
        raise ValueError("actor must be a non-empty string of at most 120 characters")


def _row_to_record(row: sqlite3.Row) -> dict:
    return {
        "worker_id": row["worker_id"],
        "version": row["version"],
        "config": json.loads(row["config_json"]),
        "source_kind": row["source_kind"],
        "source_ref": row["source_ref"],
        "actor": row["actor"],
        "rationale": row["rationale"],
        "created_at": row["created_at"],
    }


def record_config_version(
    worker_id: str,
    config: dict,
    *,
    source_kind: str,
    source_ref: str,
    actor: str,
    rationale: str = "",
) -> dict:
    """Append the next immutable configuration version for one worker.

    Version numbers are allocated monotonically per worker inside an
    immediate transaction, so concurrent writers cannot collide.
    ``source_ref`` must identify the human-approved change being recorded
    (proposal/promotion/review identifier); ``actor`` is the reviewer or
    system identity making the record.
    """
    _validate_worker(worker_id)
    encoded = _encode_config(config)
    _validate_ref_fields(source_kind, source_ref, actor)
    if not isinstance(rationale, str) or len(rationale) > 2000:
        raise ValueError("rationale must be a string of at most 2000 characters")
    created_at = datetime.now(timezone.utc).isoformat()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS next_version "
            "FROM agent_config_versions WHERE worker_id = ?",
            (worker_id,),
        ).fetchone()
        version = int(row["next_version"])
        db.execute(
            "INSERT INTO agent_config_versions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (worker_id, version, encoded, source_kind, source_ref.strip(),
             actor.strip(), rationale.strip(), created_at),
        )
    return {
        "worker_id": worker_id,
        "version": version,
        "config": config,
        "source_kind": source_kind,
        "source_ref": source_ref.strip(),
        "actor": actor.strip(),
        "rationale": rationale.strip(),
        "created_at": created_at,
    }


def list_config_versions(worker_id: str, limit: int = 50) -> dict:
    """List one worker's configuration versions, newest first."""
    _validate_worker(worker_id)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError("limit must be between 1 and 200")
    with _connect() as db:
        rows = db.execute(
            "SELECT * FROM agent_config_versions WHERE worker_id = ? "
            "ORDER BY version DESC LIMIT ?",
            (worker_id, limit),
        ).fetchall()
        total = db.execute(
            "SELECT COUNT(*) FROM agent_config_versions WHERE worker_id = ?",
            (worker_id,),
        ).fetchone()[0]
    return {
        "worker_id": worker_id,
        "count": len(rows),
        "total_versions": total,
        "versions": [_row_to_record(row) for row in rows],
    }


def get_config_version(worker_id: str, version: int) -> dict | None:
    """Return one worker's exact configuration version, or None if absent."""
    _validate_worker(worker_id)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError("version must be a positive integer")
    with _connect() as db:
        row = db.execute(
            "SELECT * FROM agent_config_versions WHERE worker_id = ? AND version = ?",
            (worker_id, version),
        ).fetchone()
    return _row_to_record(row) if row is not None else None


def current_config(worker_id: str) -> dict | None:
    """Return the worker's latest configuration version, or None if unversioned."""
    _validate_worker(worker_id)
    with _connect() as db:
        row = db.execute(
            "SELECT * FROM agent_config_versions WHERE worker_id = ? "
            "ORDER BY version DESC LIMIT 1",
            (worker_id,),
        ).fetchone()
    return _row_to_record(row) if row is not None else None
