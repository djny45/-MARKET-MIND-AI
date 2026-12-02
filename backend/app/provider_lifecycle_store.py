"""Durable, append-only provider lifecycle event storage.

Lifecycle events describe transport state only. They do not establish that
market data is live, fresh, licensed, or suitable for any downstream action.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any

from .market_store import _connect

_ALLOWED_EVENT_TYPES = {
    "connected", "disconnected", "heartbeat", "reconnecting", "provider_error",
}
_SAFE_PROVIDER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _timestamp(value: datetime, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.isoformat()


def record_provider_lifecycle_event(
    provider: str,
    event_id: str,
    event_type: str,
    *,
    event_at: datetime,
    received_at: datetime | None = None,
    payload_digest: str | None = None,
) -> dict[str, Any]:
    """Persist one event; repeated (provider, event_id) deliveries are ignored."""
    name = str(provider).strip()
    stable_id = str(event_id).strip()
    kind = str(event_type).strip().lower()
    if not _SAFE_PROVIDER.fullmatch(name):
        raise ValueError("provider must be a non-empty safe identifier")
    if not stable_id or len(stable_id) > 256:
        raise ValueError("event_id must be non-empty and at most 256 characters")
    if kind not in _ALLOWED_EVENT_TYPES:
        raise ValueError(f"unsupported provider lifecycle event: {event_type}")
    event_time = _timestamp(event_at, "event_at")
    received_time = _timestamp(received_at or datetime.now(timezone.utc), "received_at")
    digest = str(payload_digest).strip() if payload_digest is not None else None
    if digest is not None and (not digest or len(digest) > 256):
        raise ValueError("payload_digest must be non-empty and at most 256 characters")

    with _connect() as connection:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO provider_lifecycle_events
                (provider, event_id, event_type, event_at, received_at, payload_digest)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (name, stable_id, kind, event_time, received_time, digest),
        )
        inserted = cursor.rowcount == 1
        row = connection.execute(
            """
            SELECT provider, event_id, event_type, event_at, received_at, payload_digest
            FROM provider_lifecycle_events
            WHERE provider=? AND event_id=?
            """,
            (name, stable_id),
        ).fetchone()
    return {"inserted": inserted, "event": dict(row) if row else None}


def get_provider_lifecycle_summary(
    provider: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Return a bounded newest-first summary while preserving total event count."""
    safe_limit = max(1, min(int(limit), 100))
    name = str(provider).strip() if provider is not None else None
    if name is not None and not _SAFE_PROVIDER.fullmatch(name):
        raise ValueError("provider must be a non-empty safe identifier")

    where = " WHERE provider=?" if name is not None else ""
    params: tuple[Any, ...] = (name,) if name is not None else ()
    with _connect() as connection:
        event_count = connection.execute(
            "SELECT COUNT(*) FROM provider_lifecycle_events" + where, params
        ).fetchone()[0]
        rows = connection.execute(
            """
            SELECT provider, event_id, event_type, event_at, received_at, payload_digest
            FROM provider_lifecycle_events
            """ + where + """
            ORDER BY event_at DESC, received_at DESC, id DESC
            LIMIT ?
            """,
            (*params, safe_limit),
        ).fetchall()
    events = [dict(row) for row in rows]
    return {
        "provider": name,
        "event_count": event_count,
        "events": events,
        "latest": events[0] if events else None,
        "limit": safe_limit,
        "data_note": (
            "Lifecycle events are persisted transport evidence only; they do not "
            "prove market-data availability, freshness, authenticity, or LIVE status."
        ),
    }
