"""Deterministic, research-only market-structure features.

This original implementation is inspired by the documented feature vocabulary
of Smart Money Concepts (swing points and fair-value gaps). It deliberately
uses confirmed pivots only: a pivot at index i is not exposed until the right
confirmation window has closed. No future candle is used to timestamp a signal.
"""
from __future__ import annotations

import math
from typing import Any


def _validate_ohlc(high: list[float], low: list[float], close: list[float]) -> tuple[list[float], list[float], list[float]]:
    if not (len(high) == len(low) == len(close)):
        raise ValueError("high, low, and close must have equal lengths")
    if len(close) < 3:
        raise ValueError("at least 3 bars are required")
    h, l, c = [float(x) for x in high], [float(x) for x in low], [float(x) for x in close]
    for i, (hi, lo, cl) in enumerate(zip(h, l, c)):
        if not all(math.isfinite(x) for x in (hi, lo, cl)):
            raise ValueError(f"OHLC values at index {i} must be finite")
        if lo <= 0 or hi <= 0 or cl <= 0 or hi < lo or not (lo <= cl <= hi):
            raise ValueError(f"invalid OHLC envelope at index {i}")
    return h, l, c


def analyze_market_structure(
    high: list[float],
    low: list[float],
    close: list[float],
    *,
    swing_length: int = 3,
) -> dict[str, Any]:
    """Return confirmed swing levels, BOS/CHoCH events and three-bar FVGs.

    Swing pivots require `swing_length` bars on both sides. The pivot only
    becomes available at `confirmed_at = pivot_index + swing_length`.
    Break events are evaluated on the current closed bar against the latest
    previously confirmed swing level.
    """
    h, l, c = _validate_ohlc(high, low, close)
    if isinstance(swing_length, bool) or not isinstance(swing_length, int) or not 1 <= swing_length <= 100:
        raise ValueError("swing_length must be an integer between 1 and 100")
    n = len(c)
    swings: list[dict[str, Any]] = []
    confirmed_by_bar: dict[int, list[dict[str, Any]]] = {}
    for pivot in range(swing_length, n - swing_length):
        left = pivot - swing_length
        right = pivot + swing_length
        if h[pivot] >= max(h[left:pivot]) and h[pivot] > max(h[pivot + 1:right + 1]):
            item = {"kind": "swing_high", "index": pivot, "confirmed_at": right, "level": h[pivot]}
            swings.append(item)
            confirmed_by_bar.setdefault(right, []).append(item)
        if l[pivot] <= min(l[left:pivot]) and l[pivot] < min(l[pivot + 1:right + 1]):
            item = {"kind": "swing_low", "index": pivot, "confirmed_at": right, "level": l[pivot]}
            swings.append(item)
            confirmed_by_bar.setdefault(right, []).append(item)

    latest_high: dict[str, Any] | None = None
    latest_low: dict[str, Any] | None = None
    broken_highs: set[int] = set()
    broken_lows: set[int] = set()
    events: list[dict[str, Any]] = []
    trend = 0
    for bar in range(n):
        for item in sorted(confirmed_by_bar.get(bar, []), key=lambda row: row["index"]):
            if item["kind"] == "swing_high":
                latest_high = item
            else:
                latest_low = item
        if latest_high and latest_high["index"] not in broken_highs and c[bar] > latest_high["level"]:
            event_type = "BOS" if trend >= 0 else "CHoCH"
            events.append({
                "type": event_type, "direction": "bullish", "bar_index": bar,
                "level": latest_high["level"], "swing_index": latest_high["index"],
                "confirmed_at": bar,
            })
            broken_highs.add(latest_high["index"])
            trend = 1
        if latest_low and latest_low["index"] not in broken_lows and c[bar] < latest_low["level"]:
            event_type = "BOS" if trend <= 0 else "CHoCH"
            events.append({
                "type": event_type, "direction": "bearish", "bar_index": bar,
                "level": latest_low["level"], "swing_index": latest_low["index"],
                "confirmed_at": bar,
            })
            broken_lows.add(latest_low["index"])
            trend = -1

    fvgs: list[dict[str, Any]] = []
    for i in range(2, n):
        # A gap is known only after the third candle closes (index i).
        if l[i] > h[i - 2]:
            fvgs.append({
                "type": "fair_value_gap", "direction": "bullish",
                "bar_index": i, "created_at": i,
                "top": l[i], "bottom": h[i - 2],
            })
        elif h[i] < l[i - 2]:
            fvgs.append({
                "type": "fair_value_gap", "direction": "bearish",
                "bar_index": i, "created_at": i,
                "top": l[i - 2], "bottom": h[i],
            })

    return {
        "method": "market_structure_confirmed_pivots_v1",
        "swing_length": swing_length,
        "swings": sorted(swings, key=lambda row: (row["confirmed_at"], row["index"], row["kind"])),
        "events": events,
        "fair_value_gaps": fvgs,
        "latest_confirmed_trend": {0: "unknown", 1: "bullish", -1: "bearish"}[trend],
        "lookahead_policy": "confirmed_pivots_only",
        "research_only": True,
        "broker_execution": False,
        "limitations": [
            "Swing levels are only emitted after the right-side confirmation window closes.",
            "BOS and CHoCH are descriptive close-based events, not forecasts.",
            "FVG detection is a simple three-bar OHLC gap definition and does not establish institutional order flow.",
        ],
    }
