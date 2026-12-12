"""Normalize Binance Spot public aggregate-trade events for research calculations.

This module does not create WebSocket connections or submit orders. It validates
public market-data messages and converts them to the internal trade-print shape
used by orderflow_research.aggregate_trade_footprint.
"""
from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any


SOURCE = "binance_spot_public_aggTrade"
EVENT_TYPE = "aggTrade"


class MarketDataNormalizationError(ValueError):
    """Raised when a public exchange message is invalid or incomplete."""


def _positive_decimal(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise MarketDataNormalizationError(f"{field} must be a positive numeric string or number")
    if not isinstance(value, (str, int, float)):
        raise MarketDataNormalizationError(f"{field} must be a positive numeric string or number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise MarketDataNormalizationError(f"{field} must be numeric") from exc
    if not math.isfinite(number) or number <= 0:
        raise MarketDataNormalizationError(f"{field} must be finite and positive")
    return number


def _nonnegative_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise MarketDataNormalizationError(f"{field} must be a non-negative integer")
    return value


def _utc_timestamp(milliseconds: Any, field: str) -> str:
    if isinstance(milliseconds, bool) or not isinstance(milliseconds, int) or milliseconds <= 0:
        raise MarketDataNormalizationError(f"{field} must be a positive Unix-millisecond integer")
    try:
        stamp = datetime.fromtimestamp(milliseconds / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise MarketDataNormalizationError(f"{field} is outside the supported timestamp range") from exc
    return stamp.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def normalize_binance_spot_agg_trade(event: dict[str, Any]) -> dict[str, Any]:
    """Convert one Binance Spot `aggTrade` event into an internal trade print.

    Binance's `m` flag means "is the buyer the market maker?". If true, the
    buyer was passive and the seller was the aggressor. If false, the buyer
    was the aggressor. No side is inferred from candle data or price movement.
    """
    if not isinstance(event, dict):
        raise MarketDataNormalizationError("event must be an object")
    if event.get("e") != EVENT_TYPE:
        raise MarketDataNormalizationError("event type must be aggTrade")

    required = ("s", "a", "p", "q", "T", "E", "m")
    missing = [key for key in required if key not in event]
    if missing:
        raise MarketDataNormalizationError(f"missing required Binance fields: {', '.join(missing)}")

    symbol = event["s"]
    if not isinstance(symbol, str) or not symbol or symbol != symbol.upper():
        raise MarketDataNormalizationError("s must be a non-empty uppercase exchange symbol")

    aggregate_trade_id = _nonnegative_int(event["a"], "a")
    price = _positive_decimal(event["p"], "p")
    quantity = _positive_decimal(event["q"], "q")
    trade_timestamp = _utc_timestamp(event["T"], "T")
    event_timestamp = _utc_timestamp(event["E"], "E")
    buyer_is_maker = event["m"]
    if not isinstance(buyer_is_maker, bool):
        raise MarketDataNormalizationError("m must be a boolean buyer-is-maker flag")

    aggressor_side = "sell" if buyer_is_maker else "buy"
    return {
        "timestamp": trade_timestamp,
        "price": price,
        "quantity": quantity,
        "aggressor_side": aggressor_side,
        "source": SOURCE,
        "source_event_type": EVENT_TYPE,
        "symbol": symbol,
        "exchange_trade_id": aggregate_trade_id,
        "source_event_timestamp": event_timestamp,
        "timestamp_unit": "milliseconds",
        "side_method": "binance_buyer_is_maker_flag",
        "market_data_only": True,
        "research_only": True,
        "broker_execution": False,
    }


def normalize_binance_spot_agg_trade_batch(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize a batch atomically; one invalid event rejects the whole batch."""
    if not isinstance(events, list) or not events:
        raise MarketDataNormalizationError("events must be a non-empty list")
    normalized = [normalize_binance_spot_agg_trade(event) for event in events]
    seen: set[tuple[str, int]] = set()
    for item in normalized:
        key = (item["symbol"], item["exchange_trade_id"])
        if key in seen:
            raise MarketDataNormalizationError(
                f"duplicate aggregate trade id {key[1]} for {key[0]} in batch"
            )
        seen.add(key)
    return normalized
