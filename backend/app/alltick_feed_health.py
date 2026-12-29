"""Redacted AllTick feed-health and provenance event contract (Issue #149).

Connection health and observability ONLY:
- Accepts normalized, already-redacted internal feed-health events from the
  backend AllTick bridge (never raw public webhooks containing API tokens).
- Validates timestamps, counts, provider identity, and status strictly.
- Uses stable event_id + durable SQLite idempotency_key to prevent duplicate
  audit records across executions and support timeout-as-uncertain inspection.
- Strictly research-only: never initiates trades or modifies subscriptions.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from . import sqlite_tuning

ALLOWED_PROVIDERS = frozenset({"alltick"})
ALLOWED_CATEGORIES = frozenset({"stock", "kline", "crypto", "forex", "commodities"})
ALLOWED_STATES = frozenset({"connected", "disconnected", "reconnecting"})
ALLOWED_STATUSES = frozenset({"healthy", "degraded", "disconnected", "rate_limited", "auth_error", "stale"})
SECRET_LEAK_RE = re.compile(r"(ALLTICK_API_TOKEN|Bearer\s+[A-Za-z0-9._-]{12,}|token=[A-Za-z0-9._-]{12,})", re.IGNORECASE)
STALE_TICK_THRESHOLD_SECONDS = 60.0

router = APIRouter(tags=["alltick-feed-health"])


def _db_path(db_path: Path | None = None) -> Path:
    return db_path if db_path is not None else Path(os.getenv("MARKET_MIND_DB", "./data/market_mind.db"))


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = _db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_tuning.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE IF NOT EXISTS alltick_feed_health_events (
            event_id TEXT PRIMARY KEY,
            idempotency_key TEXT NOT NULL UNIQUE,
            provider TEXT NOT NULL,
            connection_category TEXT NOT NULL,
            state TEXT NOT NULL,
            status TEXT NOT NULL,
            reason TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            retrieved_at TEXT NOT NULL,
            sequence_gap_count INTEGER NOT NULL,
            active_product_count INTEGER NOT NULL,
            plan_limit_profile TEXT NOT NULL,
            alerts_json TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_alltick_fh_recorded "
        "ON alltick_feed_health_events (recorded_at DESC)"
    )
    return db


def _parse_iso_utc(value: Any, field_name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} is required and must be an ISO-8601 timestamp with timezone")
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid ISO-8601 timestamp") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{field_name} must include timezone offset")
    return dt.astimezone(timezone.utc)


def _non_negative_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer")
    return value


def validate_feed_health_event(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a redacted AllTick feed-health event."""
    if not isinstance(payload, dict):
        raise ValueError("event payload must be a JSON object")

    raw_text = json.dumps(payload, ensure_ascii=False)
    if SECRET_LEAK_RE.search(raw_text):
        raise ValueError("event payload must not contain credentials or API tokens")

    provider = str(payload.get("provider") or "").strip().lower()
    if provider not in ALLOWED_PROVIDERS:
        raise ValueError(f"provider must be one of {sorted(ALLOWED_PROVIDERS)}")

    category = str(payload.get("connection_category") or "").strip().lower()
    if category not in ALLOWED_CATEGORIES:
        raise ValueError(f"connection_category must be one of {sorted(ALLOWED_CATEGORIES)}")

    state = str(payload.get("state") or "").strip().lower()
    if state not in ALLOWED_STATES:
        raise ValueError(f"state must be one of {sorted(ALLOWED_STATES)}")

    status = str(payload.get("status") or "").strip().lower()
    if status not in ALLOWED_STATUSES:
        raise ValueError(f"status must be one of {sorted(ALLOWED_STATUSES)}")

    observed_dt = _parse_iso_utc(payload.get("observed_at"), "observed_at")
    retrieved_dt = _parse_iso_utc(payload.get("retrieved_at"), "retrieved_at")

    seq_gaps = _non_negative_int(payload.get("sequence_gap_count"), "sequence_gap_count")
    active_products = _non_negative_int(payload.get("active_product_count"), "active_product_count")
    max_products = _non_negative_int(payload.get("plan_max_products", 5), "plan_max_products")
    heartbeat_timeouts = _non_negative_int(payload.get("heartbeat_timeout_count", 0), "heartbeat_timeout_count")

    plan_profile = str(payload.get("plan_limit_profile") or "").strip()
    if not plan_profile or len(plan_profile) > 80:
        raise ValueError("plan_limit_profile must be a non-empty string of at most 80 characters")

    reason = str(payload.get("reason") or "").strip()
    if not reason or len(reason) > 500:
        raise ValueError("reason must be a non-empty string of at most 500 characters")

    http_code = payload.get("http_status_code")
    if http_code is not None and (isinstance(http_code, bool) or not isinstance(http_code, int)):
        raise ValueError("http_status_code must be an integer when provided")

    last_tick_age = payload.get("last_tick_age_seconds")
    if last_tick_age is not None:
        if isinstance(last_tick_age, bool) or not isinstance(last_tick_age, (int, float)) or not math.isfinite(float(last_tick_age)) or float(last_tick_age) < 0:
            raise ValueError("last_tick_age_seconds must be a non-negative finite number")
        last_tick_age = float(last_tick_age)

    unknown_symbols = payload.get("unknown_symbols") or []
    if not isinstance(unknown_symbols, list) or not all(isinstance(s, str) for s in unknown_symbols):
        raise ValueError("unknown_symbols must be a list of strings")

    # Derive explicit alert flags per Issue #149
    alerts: list[str] = []
    if state == "disconnected" or status == "disconnected":
        alerts.append("disconnected_stream")
    if heartbeat_timeouts >= 2:
        alerts.append("repeated_heartbeat_timeout")
    if seq_gaps > 0:
        alerts.append("sequence_gap")
    if unknown_symbols:
        alerts.append("unknown_symbol")
    if max_products > 0 and active_products >= max_products:
        alerts.append("product_cap_reached")
    if http_code in (605, 606) or status == "rate_limited" or "605" in reason or "606" in reason:
        alerts.append("rate_limit_605_606")
    if http_code == 401 or status == "auth_error" or "401" in reason:
        alerts.append("auth_error_401")
    if status == "stale" or (last_tick_age is not None and last_tick_age > STALE_TICK_THRESHOLD_SECONDS):
        alerts.append("stale_last_tick")

    observed_iso = observed_dt.isoformat().replace("+00:00", "Z")
    retrieved_iso = retrieved_dt.isoformat().replace("+00:00", "Z")

    canonical_basis = f"{provider}|{category}|{state}|{status}|{observed_iso}|{seq_gaps}|{active_products}|{reason}"
    derived_hash = hashlib.sha256(canonical_basis.encode("utf-8")).hexdigest()[:32]
    event_id = str(payload.get("event_id") or f"alltick-fh-{derived_hash[:16]}").strip()
    idempotency_key = str(payload.get("idempotency_key") or f"idem-{derived_hash}").strip()
    if len(event_id) > 80 or len(idempotency_key) > 120:
        raise ValueError("event_id / idempotency_key exceeds maximum length")

    return {
        "event_id": event_id,
        "idempotency_key": idempotency_key,
        "provider": provider,
        "connection_category": category,
        "state": state,
        "status": status,
        "reason": reason,
        "observed_at": observed_iso,
        "retrieved_at": retrieved_iso,
        "sequence_gap_count": seq_gaps,
        "active_product_count": active_products,
        "plan_limit_profile": plan_profile,
        "alerts": sorted(set(alerts)),
        "research_only": True,
        "broker_execution": False,
        "subscription_mutation": False,
    }


def record_feed_health_event(
    payload: dict[str, Any],
    *,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Persist a validated feed-health event with durable cross-run idempotency."""
    norm = validate_feed_health_event(payload)
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    db = _connect(db_path)
    try:
        existing = db.execute(
            "SELECT event_id, recorded_at, alerts_json FROM alltick_feed_health_events "
            "WHERE idempotency_key = ? OR event_id = ?",
            (norm["idempotency_key"], norm["event_id"]),
        ).fetchone()
        if existing is not None:
            return {
                "recorded": False,
                "duplicate": True,
                "event_id": existing["event_id"],
                "idempotency_key": norm["idempotency_key"],
                "recorded_at": existing["recorded_at"],
                "alerts": json.loads(existing["alerts_json"]),
                "research_only": True,
            }

        db.execute(
            """INSERT INTO alltick_feed_health_events (
                event_id, idempotency_key, provider, connection_category, state,
                status, reason, observed_at, retrieved_at, sequence_gap_count,
                active_product_count, plan_limit_profile, alerts_json, payload_json,
                recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                norm["event_id"], norm["idempotency_key"], norm["provider"],
                norm["connection_category"], norm["state"], norm["status"],
                norm["reason"], norm["observed_at"], norm["retrieved_at"],
                norm["sequence_gap_count"], norm["active_product_count"],
                norm["plan_limit_profile"], json.dumps(norm["alerts"]),
                json.dumps(norm), now,
            ),
        )
        db.commit()
    finally:
        db.close()

    return {
        "recorded": True,
        "duplicate": False,
        "recorded_at": now,
        **norm,
    }


def get_feed_health_event(event_id: str, *, db_path: Path | None = None) -> dict[str, Any] | None:
    """Inspect a persisted feed-health event (used for timeout-as-uncertain checks)."""
    path = _db_path(db_path)
    if not path.exists():
        return None
    db = _connect(db_path)
    try:
        row = db.execute(
            "SELECT * FROM alltick_feed_health_events WHERE event_id = ? OR idempotency_key = ?",
            (event_id, event_id),
        ).fetchone()
    finally:
        db.close()
    if row is None:
        return None
    return {
        "event_id": row["event_id"],
        "idempotency_key": row["idempotency_key"],
        "provider": row["provider"],
        "connection_category": row["connection_category"],
        "state": row["state"],
        "status": row["status"],
        "reason": row["reason"],
        "observed_at": row["observed_at"],
        "retrieved_at": row["retrieved_at"],
        "sequence_gap_count": row["sequence_gap_count"],
        "active_product_count": row["active_product_count"],
        "plan_limit_profile": row["plan_limit_profile"],
        "alerts": json.loads(row["alerts_json"]),
        "recorded_at": row["recorded_at"],
        "research_only": True,
    }


def list_feed_health_events(*, limit: int = 50, db_path: Path | None = None) -> list[dict[str, Any]]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError("limit must be between 1 and 200")
    path = _db_path(db_path)
    if not path.exists():
        return []
    db = _connect(db_path)
    try:
        rows = db.execute(
            "SELECT * FROM alltick_feed_health_events ORDER BY recorded_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    finally:
        db.close()
    return [
        {
            "event_id": r["event_id"],
            "idempotency_key": r["idempotency_key"],
            "provider": r["provider"],
            "connection_category": r["connection_category"],
            "state": r["state"],
            "status": r["status"],
            "reason": r["reason"],
            "observed_at": r["observed_at"],
            "retrieved_at": r["retrieved_at"],
            "sequence_gap_count": r["sequence_gap_count"],
            "active_product_count": r["active_product_count"],
            "plan_limit_profile": r["plan_limit_profile"],
            "alerts": json.loads(r["alerts_json"]),
            "recorded_at": r["recorded_at"],
        }
        for r in rows
    ]


class FeedHealthEventRequest(BaseModel):
    provider: str = Field(...)
    connection_category: str = Field(...)
    state: str = Field(...)
    status: str = Field(...)
    reason: str = Field(...)
    observed_at: str = Field(...)
    retrieved_at: str = Field(...)
    sequence_gap_count: int = Field(default=0)
    active_product_count: int = Field(default=0)
    plan_limit_profile: str = Field(...)
    plan_max_products: int = Field(default=5)
    heartbeat_timeout_count: int = Field(default=0)
    http_status_code: int | None = Field(default=None)
    last_tick_age_seconds: float | None = Field(default=None)
    unknown_symbols: list[str] = Field(default_factory=list)
    event_id: str | None = Field(default=None)
    idempotency_key: str | None = Field(default=None)


@router.post("/api/alltick/feed-health/events")
def api_record_alltick_feed_health(req: FeedHealthEventRequest):
    try:
        return record_feed_health_event(req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/alltick/feed-health/events/{event_id}")
def api_get_alltick_feed_health(event_id: str):
    item = get_feed_health_event(event_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Feed-health event not found")
    return item


@router.get("/api/alltick/feed-health/events")
def api_list_alltick_feed_health(limit: int = Query(default=50, ge=1, le=200)):
    items = list_feed_health_events(limit=limit)
    return {"count": len(items), "events": items, "research_only": True}
