"""Provider-neutral raw order-flow event ingestion, validation, and profile analytics (Issue #138).

Design invariants:
- Preserves venue, instrument, provider, source_event_id, exchange_ts, receive_ts,
  sequence_number, and raw_payload_ref on every accepted event.
- Detects malformed events, symbol mismatch, duplicate event IDs, sequence gaps,
  out-of-order events, stale feeds, future timestamps, reconnects, and snapshot resync.
- Never derives footprint or DOM history from OHLCV candles.
- Keeps DOM heatmap and replay explicitly UNAVAILABLE until adequate depth
  snapshots and incremental updates are persisted.
- Research-only: no broker execution, order routing, or wallet signing.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

VALID_SIDES = frozenset({"buy", "sell"})
MIN_DEPTH_UPDATES_FOR_HEATMAP = 50


def _parse_ts(value: Any, name: str) -> datetime:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(float(value)):
            raise ValueError(f"{name} must be finite")
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    if isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{name} must be valid ISO-8601") from exc
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValueError(f"{name} must include timezone")
        return dt.astimezone(timezone.utc)
    raise ValueError(f"{name} must be ISO-8601 or Unix epoch")


def _finite_pos(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric")
    f = float(value)
    if not math.isfinite(f) or f <= 0:
        raise ValueError(f"{name} must be positive and finite")
    return f


def validate_orderflow_stream(
    events: list[dict[str, Any]],
    *,
    expected_instrument: str,
    max_stale_seconds: float = 30.0,
    max_future_skew_seconds: float = 5.0,
) -> dict[str, Any]:
    """Validate a raw public trade or depth update stream with provenance & integrity diagnostics."""
    if not isinstance(events, list):
        raise ValueError("events must be a list")
    target_sym = (expected_instrument or "").strip().upper()
    if not target_sym:
        raise ValueError("expected_instrument is required")

    accepted: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    last_seq: int | None = None
    last_exchange_dt: datetime | None = None
    reconnect_count = 0
    resync_count = 0
    depth_snapshot_count = 0
    depth_update_count = 0

    for idx, ev in enumerate(events):
        if not isinstance(ev, dict):
            anomalies.append({"index": idx, "kind": "malformed_event", "detail": "event is not a dict"})
            continue

        kind = str(ev.get("event_type") or "trade").strip().lower()
        if kind == "reconnect":
            reconnect_count += 1
            last_seq = None
            continue
        if kind == "snapshot_resync":
            snap_seq = ev.get("sequence_number")
            if isinstance(snap_seq, bool) or not isinstance(snap_seq, int) or snap_seq < 0:
                anomalies.append({"index": idx, "kind": "malformed_event", "detail": "snapshot_resync missing non-negative sequence_number"})
                continue
            last_seq = snap_seq
            resync_count += 1
            depth_snapshot_count += 1
            continue

        # Required provenance fields
        venue = str(ev.get("venue") or "").strip()
        provider = str(ev.get("provider") or "").strip()
        instrument = str(ev.get("instrument") or "").strip().upper()
        source_event_id = str(ev.get("source_event_id") or "").strip()
        raw_payload_ref = str(ev.get("raw_payload_ref") or "").strip()
        seq = ev.get("sequence_number")

        if not all((venue, provider, instrument, source_event_id, raw_payload_ref)):
            anomalies.append({"index": idx, "kind": "malformed_event", "detail": "missing required provenance field"})
            continue
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            anomalies.append({"index": idx, "kind": "malformed_event", "detail": "invalid sequence_number"})
            continue
        if instrument != target_sym:
            anomalies.append({"index": idx, "kind": "symbol_mismatch", "expected": target_sym, "got": instrument})
            continue
        if source_event_id in seen_ids:
            anomalies.append({"index": idx, "kind": "duplicate_event_id", "source_event_id": source_event_id})
            continue

        try:
            ex_dt = _parse_ts(ev.get("exchange_ts"), "exchange_ts")
            rx_dt = _parse_ts(ev.get("receive_ts"), "receive_ts")
            price = _finite_pos(ev.get("price"), "price")
            size = _finite_pos(ev.get("size"), "size")
        except ValueError as exc:
            anomalies.append({"index": idx, "kind": "malformed_event", "detail": str(exc)})
            continue

        # Stale / future timestamp checks
        lag_sec = (rx_dt - ex_dt).total_seconds()
        if lag_sec < -max_future_skew_seconds:
            anomalies.append({"index": idx, "kind": "future_timestamp", "lag_seconds": round(lag_sec, 3)})
            continue
        if lag_sec > max_stale_seconds:
            anomalies.append({"index": idx, "kind": "stale_feed", "lag_seconds": round(lag_sec, 3)})

        # Sequence & timestamp ordering checks
        if last_seq is not None:
            if seq < last_seq:
                anomalies.append({"index": idx, "kind": "out_of_order", "expected_min": last_seq + 1, "got": seq})
                continue
            if seq > last_seq + 1:
                anomalies.append({"index": idx, "kind": "sequence_gap", "expected": last_seq + 1, "got": seq, "missed": seq - last_seq - 1})
        if last_exchange_dt is not None and ex_dt < last_exchange_dt:
            anomalies.append({"index": idx, "kind": "out_of_order_timestamp", "source_event_id": source_event_id})
            continue

        side = str(ev.get("aggressor_side") or "").strip().lower() or None
        if kind == "trade" and side is not None and side not in VALID_SIDES:
            anomalies.append({"index": idx, "kind": "malformed_event", "detail": "aggressor_side must be buy/sell or omitted"})
            continue

        if kind == "depth_update":
            depth_update_count += 1

        seen_ids.add(source_event_id)
        last_seq = seq
        last_exchange_dt = ex_dt
        accepted.append({
            "event_type": kind,
            "venue": venue,
            "instrument": instrument,
            "provider": provider,
            "source_event_id": source_event_id,
            "exchange_ts": ex_dt.isoformat().replace("+00:00", "Z"),
            "receive_ts": rx_dt.isoformat().replace("+00:00", "Z"),
            "sequence_number": seq,
            "raw_payload_ref": raw_payload_ref,
            "price": price,
            "size": size,
            "aggressor_side": side,
        })

    has_aggressor = any(e["event_type"] == "trade" and e["aggressor_side"] in VALID_SIDES for e in accepted)
    dom_available = depth_snapshot_count >= 1 and depth_update_count >= MIN_DEPTH_UPDATES_FOR_HEATMAP

    return {
        "instrument": target_sym,
        "accepted_count": len(accepted),
        "anomaly_count": len(anomalies),
        "anomalies": anomalies,
        "reconnect_count": reconnect_count,
        "resync_count": resync_count,
        "aggressor_semantics_available": has_aggressor,
        "footprint_status": "AVAILABLE" if has_aggressor else "UNAVAILABLE",
        "dom_heatmap_status": "AVAILABLE" if dom_available else "UNAVAILABLE",
        "dom_replay_status": "AVAILABLE" if dom_available else "UNAVAILABLE",
        "accepted_events": accepted,
        "research_only": True,
        "broker_execution": False,
    }


def compute_volume_profile(
    trades: list[dict[str, Any]],
    *,
    tick_size: float = 1.0,
    value_area_pct: float = 0.70,
) -> dict[str, Any]:
    """Deterministic Volume Profile (POC, VAH, VAL) over provenance-bearing trades."""
    tick = _finite_pos(tick_size, "tick_size")
    if not isinstance(trades, list) or not trades:
        raise ValueError("trades must be a non-empty list")
    if not 0.1 <= value_area_pct <= 0.99:
        raise ValueError("value_area_pct must be between 0.1 and 0.99")

    buckets: dict[float, float] = defaultdict(float)
    total_vol = 0.0
    for tr in trades:
        p = _finite_pos(tr.get("price"), "price")
        v = _finite_pos(tr.get("size"), "size")
        level = round(round(p / tick) * tick, 8)
        buckets[level] += v
        total_vol += v

    levels = sorted(buckets.keys())
    poc = max(levels, key=lambda lv: (buckets[lv], -lv))
    poc_idx = levels.index(poc)

    target_vol = total_vol * value_area_pct
    acc_vol = buckets[poc]
    lo = hi = poc_idx
    while acc_vol < target_vol and (lo > 0 or hi < len(levels) - 1):
        left_v = buckets[levels[lo - 1]] if lo > 0 else -1.0
        right_v = buckets[levels[hi + 1]] if hi < len(levels) - 1 else -1.0
        if right_v >= left_v and hi < len(levels) - 1:
            hi += 1
            acc_vol += buckets[levels[hi]]
        elif lo > 0:
            lo -= 1
            acc_vol += buckets[levels[lo]]
        else:
            break

    return {
        "poc": poc,
        "vah": levels[hi],
        "val": levels[lo],
        "total_volume": round(total_vol, 6),
        "value_area_volume_pct": round(acc_vol / total_vol, 4),
        "levels": [{"price": lv, "volume": round(buckets[lv], 6)} for lv in levels],
        "research_only": True,
    }


def compute_tpo_profile(
    bars: list[dict[str, Any]],
    *,
    tick_size: float = 1.0,
) -> dict[str, Any]:
    """Deterministic Time-Price-Opportunity (TPO) profile over provenance-bearing session bars."""
    tick = _finite_pos(tick_size, "tick_size")
    if not isinstance(bars, list) or not bars:
        raise ValueError("bars must be a non-empty list")

    counts: dict[float, int] = defaultdict(int)
    for b in bars:
        lo = _finite_pos(b.get("low"), "low")
        hi = _finite_pos(b.get("high"), "high")
        if hi < lo:
            raise ValueError("bar high must be >= low")
        start = math.floor(lo / tick)
        end = math.ceil(hi / tick)
        if end - start > 5000:
            raise ValueError("tick_size too small for bar range")
        for step in range(start, end + 1):
            counts[round(step * tick, 8)] += 1

    levels = sorted(counts.keys())
    tpo_poc = max(levels, key=lambda lv: (counts[lv], -lv))
    total_tpos = sum(counts.values())
    poc_idx = levels.index(tpo_poc)
    target = total_tpos * 0.70
    acc = counts[tpo_poc]
    lo = hi = poc_idx
    while acc < target and (lo > 0 or hi < len(levels) - 1):
        lv_v = counts[levels[lo - 1]] if lo > 0 else -1
        rv_v = counts[levels[hi + 1]] if hi < len(levels) - 1 else -1
        if rv_v >= lv_v and hi < len(levels) - 1:
            hi += 1
            acc += counts[levels[hi]]
        elif lo > 0:
            lo -= 1
            acc += counts[levels[lo]]
        else:
            break

    return {
        "tpo_poc": tpo_poc,
        "tpo_vah": levels[hi],
        "tpo_val": levels[lo],
        "total_tpos": total_tpos,
        "level_count": len(levels),
        "research_only": True,
    }
