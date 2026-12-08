"""Deterministic liquidity analytics from real order-book and trade observations.

Every value is derived from the supplied exchange observations. No price,
volume, liquidity level, side, or signal is synthesized. The output is
research-only and never implies broker execution.
"""
from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any, Iterable

from .orderflow_research import aggregate_trade_footprint


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def _levels(rows: Any, side: str, depth_levels: int) -> list[tuple[float, float]]:
    if not isinstance(rows, (list, tuple)) or not rows:
        raise ValueError(f"{side} must be a non-empty list of [price, quantity]")
    parsed: list[tuple[float, float]] = []
    for index, row in enumerate(rows[:depth_levels]):
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            raise ValueError(f"{side} level {index} must contain price and quantity")
        price = _finite(row[0], f"{side} price")
        quantity = _finite(row[1], f"{side} quantity")
        if price <= 0 or quantity < 0:
            raise ValueError(f"{side} price must be positive and quantity non-negative")
        if quantity == 0:
            continue
        parsed.append((price, quantity))
    if not parsed:
        raise ValueError(f"{side} has no non-zero levels")
    parsed.sort(key=lambda item: item[0], reverse=(side == "bids"))
    return parsed


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _percentile(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percentile
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _concentration(levels: list[tuple[float, float]]) -> dict[str, float]:
    quantities = [quantity for _, quantity in levels]
    total = sum(quantities)
    if total <= 0:
        return {"top_1_pct": 0.0, "top_5_pct": 0.0, "hhi": 0.0}
    ranked = sorted(quantities, reverse=True)
    shares = [quantity / total for quantity in quantities]
    return {
        "top_1_pct": round(ranked[0] / total * 100, 6),
        "top_5_pct": round(sum(ranked[:5]) / total * 100, 6),
        "hhi": round(sum(share * share for share in shares), 6),
    }


def _large_levels(
    levels: list[tuple[float, float]],
    *,
    side: str,
    minimum_levels: int = 5,
) -> tuple[list[dict[str, Any]], float | None]:
    if len(levels) < minimum_levels:
        return [], None
    quantities = [quantity for _, quantity in levels]
    median = _median(quantities)
    p95 = _percentile(quantities, 0.95)
    threshold = max(median * 3, p95)
    flagged = [
        {
            "side": side,
            "price": price,
            "quantity": quantity,
            "multiple_of_median": round(quantity / median, 6) if median else None,
            "threshold": round(threshold, 6),
            "observation": "Displayed level is large relative to this snapshot only.",
        }
        for price, quantity in levels
        if quantity >= threshold and quantity > median
    ]
    return flagged, round(threshold, 6)


def order_book_metrics(
    bids: Any,
    asks: Any,
    *,
    depth_levels: int = 20,
    heatmap_bins: int = 12,
) -> dict[str, Any]:
    """Calculate spread, depth, imbalance, concentration and a real-level heatmap."""
    if isinstance(depth_levels, bool) or not isinstance(depth_levels, int) or not 1 <= depth_levels <= 100:
        raise ValueError("depth_levels must be between 1 and 100")
    if isinstance(heatmap_bins, bool) or not isinstance(heatmap_bins, int) or not 2 <= heatmap_bins <= 100:
        raise ValueError("heatmap_bins must be between 2 and 100")

    bid_rows = _levels(bids, "bids", depth_levels)
    ask_rows = _levels(asks, "asks", depth_levels)
    if bid_rows[0][0] >= ask_rows[0][0]:
        raise ValueError("best bid must be below best ask")

    best_bid, best_ask = bid_rows[0][0], ask_rows[0][0]
    mid = (best_bid + best_ask) / 2
    spread = best_ask - best_bid
    bid_depth = sum(quantity for _, quantity in bid_rows)
    ask_depth = sum(quantity for _, quantity in ask_rows)
    total_depth = bid_depth + ask_depth
    imbalance = (bid_depth - ask_depth) / total_depth if total_depth else 0.0

    low = min(row[0] for row in bid_rows + ask_rows)
    high = max(row[0] for row in bid_rows + ask_rows)
    width = (high - low) / heatmap_bins
    heatmap = []
    for index in range(heatmap_bins):
        lower = low + index * width
        upper = high if index == heatmap_bins - 1 else lower + width
        bucket_bids = [row for row in bid_rows if lower <= row[0] < upper or (index == heatmap_bins - 1 and row[0] == upper)]
        bucket_asks = [row for row in ask_rows if lower <= row[0] < upper or (index == heatmap_bins - 1 and row[0] == upper)]
        bid_volume = sum(quantity for _, quantity in bucket_bids)
        ask_volume = sum(quantity for _, quantity in bucket_asks)
        heatmap.append({
            "price_low": lower,
            "price_high": upper,
            "bid_volume": bid_volume,
            "ask_volume": ask_volume,
            "total_volume": bid_volume + ask_volume,
            "level_count": len(bucket_bids) + len(bucket_asks),
        })

    large_bids, bid_threshold = _large_levels(bid_rows, side="bid")
    large_asks, ask_threshold = _large_levels(ask_rows, side="ask")
    return {
        "method": "level2_liquidity_metrics_v1",
        "depth_levels": depth_levels,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "mid_price": mid,
        "spread": spread,
        "spread_bps": spread / mid * 10000 if mid else None,
        "bid_depth": bid_depth,
        "ask_depth": ask_depth,
        "total_depth": total_depth,
        "imbalance": imbalance,
        "pressure": "bid" if imbalance > 0 else ("ask" if imbalance < 0 else "balanced"),
        "bid_concentration": _concentration(bid_rows),
        "ask_concentration": _concentration(ask_rows),
        "heatmap": heatmap,
        "large_orders": large_bids + large_asks,
        "large_order_thresholds": {"bid": bid_threshold, "ask": ask_threshold},
        "large_order_policy": (
            "A displayed level is flagged only when at least five levels exist on "
            "that side and its quantity is at least both the 95th percentile and "
            "three times the median. This is relative to the current snapshot."
        ),
        "limitations": [
            "Displayed depth may be cancelled and is not guaranteed executable liquidity.",
            "Hidden liquidity, queue position and future order flow are not observable.",
            "The heatmap aggregates actual order-book levels; it is not a price forecast.",
        ],
    }


def _large_trades(trades: list[dict[str, Any]], minimum: int = 5) -> list[dict[str, Any]]:
    if len(trades) < minimum:
        return []
    quantities = [trade["quantity"] for trade in trades]
    median = _median(quantities)
    p95 = _percentile(quantities, 0.95)
    threshold = max(median * 3, p95)
    flagged = [
        {
            "timestamp": trade["timestamp"],
            "price": trade["price"],
            "quantity": trade["quantity"],
            "aggressor_side": trade["aggressor_side"],
            "source": trade.get("source"),
            "threshold": round(threshold, 6),
        }
        for trade in trades
        if trade["quantity"] >= threshold and trade["quantity"] > median
    ]
    return flagged[:25]


def trade_metrics(
    trades: Any,
    *,
    price_tick: float = 1.0,
    bucket_seconds: int = 60,
) -> dict[str, Any]:
    """Aggregate genuine trade prints into volume, delta and relative-size observations."""
    if not isinstance(trades, list) or not trades:
        raise ValueError("trades must be a non-empty list")
    tick = _finite(price_tick, "price_tick")
    if tick <= 0:
        raise ValueError("price_tick must be positive")
    footprint = aggregate_trade_footprint(
        trades, price_tick=tick, bucket_seconds=bucket_seconds,
    )
    normalized = []
    for index, trade in enumerate(trades):
        if not isinstance(trade, dict):
            raise ValueError(f"trade {index} must be an object")
        price = _finite(trade.get("price"), f"trade {index} price")
        quantity = _finite(trade.get("quantity"), f"trade {index} quantity")
        if price <= 0 or quantity <= 0:
            raise ValueError(f"trade {index} price and quantity must be positive")
        side = trade.get("aggressor_side")
        if side not in {"buy", "sell"}:
            raise ValueError(f"trade {index} aggressor_side must be buy or sell")
        timestamp = trade.get("timestamp")
        if not isinstance(timestamp, str):
            raise ValueError(f"trade {index} timestamp is required")
        normalized.append({
            "price": price,
            "quantity": quantity,
            "aggressor_side": side,
            "timestamp": timestamp,
            "source": trade.get("source"),
        })
    normalized.sort(key=lambda trade: trade["timestamp"])
    total_volume = sum(trade["quantity"] for trade in normalized)
    buy_volume = sum(trade["quantity"] for trade in normalized if trade["aggressor_side"] == "buy")
    sell_volume = total_volume - buy_volume
    delta = buy_volume - sell_volume
    first_price = normalized[0]["price"]
    last_price = normalized[-1]["price"]
    notional = sum(trade["price"] * trade["quantity"] for trade in normalized)
    return {
        "method": "exchange_trade_liquidity_v1",
        "trade_count": len(normalized),
        "first_timestamp": normalized[0]["timestamp"],
        "last_timestamp": normalized[-1]["timestamp"],
        "first_price": first_price,
        "last_price": last_price,
        "price_change": last_price - first_price,
        "price_change_pct": (last_price - first_price) / first_price * 100 if first_price else None,
        "vwap": notional / total_volume if total_volume else None,
        "volume": total_volume,
        "buy_volume": buy_volume,
        "sell_volume": sell_volume,
        "delta": delta,
        "pressure": delta / total_volume if total_volume else 0.0,
        "pressure_label": "buy" if delta > 0 else ("sell" if delta < 0 else "balanced"),
        "large_trades": _large_trades(normalized),
        "buckets": footprint["buckets"],
        "limitations": [
            "Volume delta uses only the supplied exchange trade batch and its aggressor-side labels.",
            "The batch is not a complete session unless the feed has run continuously.",
            "VWAP and price change describe this batch, not a full trading day.",
        ],
    }


def research_observations(
    *,
    symbol: str,
    depth_metrics: dict[str, Any] | None,
    trade_summary: dict[str, Any] | None,
    depth_status: str,
    trade_status: str,
) -> dict[str, Any]:
    """Produce evidence-backed observations, never recommendations or predictions."""
    observations: list[dict[str, Any]] = []
    if depth_metrics:
        imbalance = depth_metrics["imbalance"]
        observations.append({
            "kind": "observation",
            "topic": "order_book_imbalance",
            "statement": (
                f"{symbol} displayed depth is {depth_metrics['pressure']} "
                f"({imbalance:.2%} bid-minus-ask imbalance) at the observed snapshot."
            ),
            "evidence": {
                "bid_depth": depth_metrics["bid_depth"],
                "ask_depth": depth_metrics["ask_depth"],
                "depth_status": depth_status,
                "best_bid": depth_metrics["best_bid"],
                "best_ask": depth_metrics["best_ask"],
            },
        })
        observations.append({
            "kind": "observation",
            "topic": "spread",
            "statement": (
                f"The observed spread is {depth_metrics['spread']} "
                f"({depth_metrics['spread_bps']:.2f} bps) around mid {depth_metrics['mid_price']}."
            ),
            "evidence": {
                "spread": depth_metrics["spread"],
                "spread_bps": depth_metrics["spread_bps"],
                "depth_status": depth_status,
            },
        })
        observations.append({
            "kind": "observation",
            "topic": "liquidity_concentration",
            "statement": (
                "Displayed depth concentration: "
                f"top five bid levels hold {depth_metrics['bid_concentration']['top_5_pct']:.2f}% "
                f"and top five ask levels hold {depth_metrics['ask_concentration']['top_5_pct']:.2f}% "
                "of their respective visible quantities."
            ),
            "evidence": {
                "bid_concentration": depth_metrics["bid_concentration"],
                "ask_concentration": depth_metrics["ask_concentration"],
            },
        })
        if depth_metrics["large_orders"]:
            observations.append({
                "kind": "observation",
                "topic": "relative_large_levels",
                "statement": (
                    f"{len(depth_metrics['large_orders'])} displayed level(s) meet the relative-size threshold "
                    "within this snapshot; these are not predictions of execution."
                ),
                "evidence": {"levels": depth_metrics["large_orders"]},
            })
    if trade_summary:
        observations.append({
            "kind": "observation",
            "topic": "volume_delta",
            "statement": (
                f"Observed trade volume is {trade_summary['volume']} with delta "
                f"{trade_summary['delta']} ({trade_summary['pressure_label']} pressure) "
                f"across {trade_summary['trade_count']} trades."
            ),
            "evidence": {
                "buy_volume": trade_summary["buy_volume"],
                "sell_volume": trade_summary["sell_volume"],
                "delta": trade_summary["delta"],
                "trade_status": trade_status,
                "first_timestamp": trade_summary["first_timestamp"],
                "last_timestamp": trade_summary["last_timestamp"],
            },
        })
        if trade_summary["large_trades"]:
            observations.append({
                "kind": "observation",
                "topic": "relative_large_trades",
                "statement": (
                    f"{len(trade_summary['large_trades'])} trade(s) are large relative to this batch; "
                    "the threshold is derived from the batch median and 95th percentile."
                ),
                "evidence": {"trades": trade_summary["large_trades"]},
            })
    if not observations:
        observations.append({
            "kind": "unavailable",
            "topic": "data_unavailable",
            "statement": f"No verified liquidity observation is available for {symbol}.",
            "evidence": {"depth_status": depth_status, "trade_status": trade_status},
        })
    return {
        "agent": {
            "department": "volume_liquidity",
            "method": "deterministic_evidence_summary_v1",
            "mode": "observations_only_not_predictions",
        },
        "observations": observations,
        "predictions": [],
        "recommendations": [],
        "limitations": [
            "Statements describe only the supplied observations and their labelled freshness.",
            "No BUY/SELL recommendation, forecast or execution instruction is produced.",
        ],
    }


def unavailable_component(reason: str) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "source": None,
        "reason": reason,
        "available": False,
    }


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def flatten_levels(levels: Iterable[Iterable[Any]]) -> list[list[float]]:
    return [[float(price), float(quantity)] for price, quantity in levels]