"""Deterministic validation/replay checks for imported market-event fixtures."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from .market_event_schemas import parse_market_event


def validate_event_replay(
    events: Iterable[dict],
    *,
    now: datetime | None = None,
    max_age_seconds: int = 300,
) -> dict:
    """Validate an ordered fixture stream and report gaps/staleness without repair.

    Input order is preserved. Duplicate IDs and out-of-order timestamps or
    sequence numbers are rejected; sequence gaps and stale observations are
    reported explicitly. Unknown trade side is never inferred.
    """
    if not isinstance(max_age_seconds, int) or isinstance(max_age_seconds, bool) or max_age_seconds < 0:
        raise ValueError("max_age_seconds must be a non-negative integer")
    if now is not None and not isinstance(now, datetime):
        raise ValueError("now must be a datetime")
    reference = datetime.now(timezone.utc) if now is None else now
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("now must include a timezone")
    reference = reference.astimezone(timezone.utc)

    seen_ids: set[tuple[str, str, str, str, str]] = set()
    last_by_stream: dict[tuple[str, str, str, str], tuple[datetime, int | None]] = {}
    gaps: list[dict] = []
    stale: list[str] = []
    unknown_side: list[str] = []
    accepted: list[str] = []
    has_trade = False

    for index, raw in enumerate(events):
        event = parse_market_event(raw)
        event_time = event.event_time.astimezone(timezone.utc)
        identity = (event.provider, event.venue, event.instrument_id, event.event_type, event.event_id)
        if identity in seen_ids:
            raise ValueError(f"duplicate event at index {index}: {event.event_id}")
        seen_ids.add(identity)

        stream = (event.provider, event.venue, event.instrument_id, event.event_type)
        previous = last_by_stream.get(stream)
        sequence = event.sequence_number
        if previous is not None:
            previous_time, previous_sequence = previous
            if event_time < previous_time:
                raise ValueError(f"out-of-order event timestamp at index {index}: {event.event_id}")
            if sequence is not None and previous_sequence is not None:
                if sequence <= previous_sequence:
                    raise ValueError(f"out-of-order sequence number at index {index}: {event.event_id}")
                if sequence > previous_sequence + 1:
                    gaps.append({
                        "event_id": event.event_id,
                        "expected_sequence": previous_sequence + 1,
                        "received_sequence": sequence,
                        "missing_count": sequence - previous_sequence - 1,
                    })
        last_by_stream[stream] = (event_time, sequence)

        age = (reference - event_time).total_seconds()
        if age > max_age_seconds:
            stale.append(event.event_id)
        if event.event_type == "trade":
            has_trade = True
            if event.payload.side == "unknown":
                unknown_side.append(event.event_id)
        accepted.append(event.event_id)

    return {
        "accepted_count": len(accepted),
        "event_ids": accepted,
        "sequence_gaps": gaps,
        "stale_event_ids": stale,
        "unknown_trade_side_event_ids": unknown_side,
        "cvd_eligible": has_trade and not unknown_side,
        "ordering": "input_order_validated_no_reordering",
        "data_note": "Fixture replay validation only. It does not authenticate provider provenance, fill missing events, or establish a live feed.",
    }
