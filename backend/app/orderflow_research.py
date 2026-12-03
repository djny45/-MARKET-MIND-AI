"""Deterministic order-flow research calculations from exchange trade prints.

This module consumes actual executions with aggressor-side classification.
It does not infer trade side from OHLC candles and does not simulate DOM.
Inputs are chronological and must carry source/timestamp provenance at ingestion.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import math
from typing import Any


def _finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def _timestamp(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(float(value)):
            raise ValueError("timestamp must be finite")
        dt = datetime.fromtimestamp(float(value), tz=timezone.utc)
    elif isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("timestamp must be ISO-8601 or Unix epoch") from exc
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValueError("timestamp must include a timezone")
        dt = dt.astimezone(timezone.utc)
    else:
        raise ValueError("timestamp must be ISO-8601 or Unix epoch")
    return dt.isoformat().replace("+00:00", "Z")


def aggregate_trade_footprint(
    trades: list[dict[str, Any]], *, price_tick: float, bucket_seconds: int = 60
) -> dict[str, Any]:
    """Aggregate exchange trade prints into time buckets and price levels.

    Every trade must include price, quantity, timestamp and aggressor_side
    ('buy' or 'sell'). These fields must be sourced from the exchange feed.
    """
    tick = _finite_number(price_tick, "price_tick")
    if tick <= 0:
        raise ValueError("price_tick must be positive")
    if isinstance(bucket_seconds, bool) or not isinstance(bucket_seconds, int) or not 1 <= bucket_seconds <= 86400:
        raise ValueError("bucket_seconds must be an integer from 1 to 86400")
    if not isinstance(trades, list) or not trades:
        raise ValueError("trades must be a non-empty list")

    buckets: dict[int, dict[int, dict[str, float]]] = defaultdict(
        lambda: defaultdict(lambda: {"buy_volume": 0.0, "sell_volume": 0.0, "trade_count": 0.0})
    )
    normalized = []
    for index, trade in enumerate(trades):
        if not isinstance(trade, dict):
            raise ValueError(f"trade {index} must be an object")
        missing = [key for key in ("price", "quantity", "timestamp", "aggressor_side") if key not in trade]
        if missing:
            raise ValueError(f"trade {index} missing required fields: {', '.join(missing)}")
        price = _finite_number(trade["price"], f"trade {index} price")
        quantity = _finite_number(trade["quantity"], f"trade {index} quantity")
        if price <= 0 or quantity <= 0:
            raise ValueError(f"trade {index} price and quantity must be positive")
        side = trade["aggressor_side"]
        if not isinstance(side, str) or side.lower() not in {"buy", "sell"}:
            raise ValueError(f"trade {index} aggressor_side must be buy or sell")
        ts = _timestamp(trade["timestamp"])
        epoch = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        bucket = int(epoch // bucket_seconds)
        # Integer tick index prevents floating-point price-level key drift.
        level = int(math.floor(price / tick + 0.5))
        row = buckets[bucket][level]
        row["buy_volume" if side.lower() == "buy" else "sell_volume"] += quantity
        row["trade_count"] += 1
        normalized.append({"timestamp": ts, "price": price, "quantity": quantity, "aggressor_side": side.lower()})

    bucket_rows = []
    total_buy = total_sell = 0.0
    cumulative_delta = 0.0
    for bucket in sorted(buckets):
        levels = []
        bucket_buy = bucket_sell = 0.0
        for level in sorted(buckets[bucket]):
            item = buckets[bucket][level]
            buy = item["buy_volume"]
            sell = item["sell_volume"]
            delta = buy - sell
            bucket_buy += buy
            bucket_sell += sell
            levels.append({
                "price": round(level * tick, 12),
                "buy_volume": buy,
                "sell_volume": sell,
                "total_volume": buy + sell,
                "delta": delta,
                "trade_count": int(item["trade_count"]),
            })
        total_buy += bucket_buy
        total_sell += bucket_sell
        bucket_delta = bucket_buy - bucket_sell
        cumulative_delta += bucket_delta
        bucket_rows.append({
            "bucket_start": datetime.fromtimestamp(bucket * bucket_seconds, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
            "buy_volume": bucket_buy,
            "sell_volume": bucket_sell,
            "total_volume": bucket_buy + bucket_sell,
            "delta": bucket_delta,
            "cumulative_delta": cumulative_delta,
            "price_levels": levels,
        })

    return {
        "method": "exchange_aggressor_trade_footprint_v1",
        "bucket_seconds": bucket_seconds,
        "price_tick": tick,
        "buckets": bucket_rows,
        "summary": {
            "trade_count": len(normalized),
            "buy_volume": total_buy,
            "sell_volume": total_sell,
            "total_volume": total_buy + total_sell,
            "delta": total_buy - total_sell,
            "cumulative_delta": cumulative_delta,
        },
        "data_requirements": [
            "Exchange trade prints with explicit aggressor-side classification",
            "Exchange event timestamp and stable price/quantity fields",
            "Correct instrument tick size",
        ],
        "research_only": True,
        "broker_execution": False,
        "limitations": [
            "No DOM or resting-liquidity inference is performed.",
            "CVD is cumulative only over the supplied trade batch; ingestion must maintain a continuous, ordered stream for session CVD.",
            "Incorrect or missing aggressor-side labels invalidate bid/ask volume attribution.",
        ],
    }


def order_book_imbalance(
    bids: list[list[float]], asks: list[list[float]], *, depth_levels: int = 10
) -> dict[str, Any]:
    """Measure a point-in-time Level-2 book; does not infer hidden liquidity."""
    if isinstance(depth_levels, bool) or not isinstance(depth_levels, int) or not 1 <= depth_levels <= 1000:
        raise ValueError("depth_levels must be an integer from 1 to 1000")

    def side_rows(rows: Any, name: str) -> list[tuple[float, float]]:
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{name} must be a non-empty list of [price, quantity] levels")
        parsed = []
        for i, row in enumerate(rows[:depth_levels]):
            if not isinstance(row, (list, tuple)) or len(row) != 2:
                raise ValueError(f"{name} level {i} must contain price and quantity")
            price = _finite_number(row[0], f"{name} price")
            qty = _finite_number(row[1], f"{name} quantity")
            if price <= 0 or qty < 0:
                raise ValueError(f"{name} price must be positive and quantity non-negative")
            parsed.append((price, qty))
        return parsed

    bid_rows = side_rows(bids, "bids")
    ask_rows = side_rows(asks, "asks")
    if bid_rows[0][0] >= ask_rows[0][0]:
        raise ValueError("best bid must be below best ask")
    bid_depth = sum(qty for _, qty in bid_rows)
    ask_depth = sum(qty for _, qty in ask_rows)
    total = bid_depth + ask_depth
    return {
        "method": "level2_depth_imbalance_v1",
        "depth_levels": depth_levels,
        "bid_depth": bid_depth,
        "ask_depth": ask_depth,
        "total_depth": total,
        "imbalance": (bid_depth - ask_depth) / total if total else 0.0,
        "best_bid": bid_rows[0][0],
        "best_ask": ask_rows[0][0],
        "mid_price": (bid_rows[0][0] + ask_rows[0][0]) / 2,
        "research_only": True,
        "broker_execution": False,
        "limitations": [
            "This is a single order-book snapshot, not a depth time series.",
            "Displayed depth may be cancelled or changed and does not prove executable liquidity.",
            "Hidden liquidity and queue position are not observable from this input.",
        ],
    }
