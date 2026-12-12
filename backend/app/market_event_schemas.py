"""Typed provider-neutral market microstructure event contracts.

These models validate imported observations; they do not authenticate providers,
establish freshness, or enable live feeds.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EventPayload(StrictModel):
    pass


class TradePayload(EventPayload):
    price: float = Field(gt=0, allow_inf_nan=False)
    quantity: float = Field(gt=0, allow_inf_nan=False)
    side: Literal["buy", "sell", "unknown"] = "unknown"


class QuotePayload(EventPayload):
    bid_price: float = Field(gt=0, allow_inf_nan=False)
    ask_price: float = Field(gt=0, allow_inf_nan=False)
    bid_size: float = Field(ge=0, allow_inf_nan=False)
    ask_size: float = Field(ge=0, allow_inf_nan=False)

    @field_validator("ask_price")
    @classmethod
    def ask_not_below_bid(cls, value, info):
        bid = info.data.get("bid_price")
        if bid is not None and value < bid:
            raise ValueError("ask_price cannot be below bid_price")
        return value


class BookLevel(StrictModel):
    price: float = Field(gt=0, allow_inf_nan=False)
    quantity: float = Field(gt=0, allow_inf_nan=False)


class OrderBookSnapshotPayload(EventPayload):
    bids: list[BookLevel] = Field(min_length=1, max_length=5000)
    asks: list[BookLevel] = Field(min_length=1, max_length=5000)


class DeltaBookLevel(StrictModel):
    # Delta levels may carry quantity 0 (level removal), unlike snapshots.
    price: float = Field(gt=0, allow_inf_nan=False)
    quantity: float = Field(ge=0, allow_inf_nan=False)


class OrderBookDeltaPayload(EventPayload):
    # Consolidated onto the live market_events contract (array form):
    # previous_sequence_number plus per-side level updates, duplicate
    # prices within a side rejected. Supersedes this branch's original
    # single-side action form.
    previous_sequence_number: int = Field(ge=0)
    bids: list[DeltaBookLevel] = Field(default_factory=list, max_length=5000)
    asks: list[DeltaBookLevel] = Field(default_factory=list, max_length=5000)

    @field_validator("bids", "asks")
    @classmethod
    def no_duplicate_prices(cls, value):
        prices = [level.price for level in value]
        if len(set(prices)) != len(prices):
            raise ValueError("duplicate price levels")
        return value


class LiquidationPayload(EventPayload):
    # Consolidated onto the live contract: exchange-native long/short and
    # generic buy/sell sides are accepted verbatim; currency optional.
    side: Literal["long", "short", "buy", "sell"]
    price: float = Field(gt=0, allow_inf_nan=False)
    quantity: float = Field(gt=0, allow_inf_nan=False)
    currency: str | None = Field(default=None, max_length=16)


class FundingPayload(EventPayload):
    rate: float = Field(allow_inf_nan=False)
    interval: str = Field(min_length=1, max_length=32)
    settlement_currency: str = Field(min_length=1, max_length=16)


class OpenInterestPayload(EventPayload):
    value: float = Field(ge=0, allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=32)


class FxRatePayload(EventPayload):
    rate: float = Field(gt=0, allow_inf_nan=False)
    base: str = Field(min_length=3, max_length=8)
    quote: str = Field(min_length=3, max_length=8)
    rate_type: str = Field(min_length=1, max_length=32)

    @field_validator("quote")
    @classmethod
    def currencies_must_differ(cls, value, info):
        base = info.data.get("base")
        if base and base.upper() == value.upper():
            raise ValueError("FX base and quote currencies must differ")
        return value


class MarketEventBase(StrictModel):
    event_id: str = Field(min_length=1, max_length=128)
    instrument_id: str = Field(min_length=1, max_length=128)
    provider: str = Field(min_length=1, max_length=128)
    venue: str = Field(min_length=1, max_length=128)
    event_time: datetime
    received_at: datetime
    sequence_number: int | None = Field(default=None, ge=0)
    status: Literal["historical", "delayed", "end_of_day", "reference", "synthetic"] = "historical"
    currency: str | None = Field(default=None, max_length=16)
    unit: str | None = Field(default=None, max_length=32)
    quality: dict[str, str | int | float | bool] = Field(default_factory=dict)

    @field_validator("event_time", "received_at")
    @classmethod
    def timestamps_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("event timestamps must include a timezone")
        return value


class TradeEvent(MarketEventBase):
    event_type: Literal["trade"]
    payload: TradePayload


class QuoteEvent(MarketEventBase):
    event_type: Literal["quote"]
    payload: QuotePayload


class OrderBookSnapshotEvent(MarketEventBase):
    event_type: Literal["order_book_snapshot"]
    payload: OrderBookSnapshotPayload


class OrderBookDeltaEvent(MarketEventBase):
    event_type: Literal["order_book_delta"]
    payload: OrderBookDeltaPayload


class LiquidationEvent(MarketEventBase):
    event_type: Literal["liquidation"]
    payload: LiquidationPayload


class FundingEvent(MarketEventBase):
    event_type: Literal["funding"]
    payload: FundingPayload


class OpenInterestEvent(MarketEventBase):
    event_type: Literal["open_interest"]
    payload: OpenInterestPayload


class FxRateEvent(MarketEventBase):
    event_type: Literal["fx_rate"]
    payload: FxRatePayload


MarketEvent = Union[
    TradeEvent, QuoteEvent, OrderBookSnapshotEvent, OrderBookDeltaEvent,
    LiquidationEvent, FundingEvent, OpenInterestEvent, FxRateEvent,
]

_EVENT_MODELS = {
    "trade": TradeEvent,
    "quote": QuoteEvent,
    "order_book_snapshot": OrderBookSnapshotEvent,
    "order_book_delta": OrderBookDeltaEvent,
    "liquidation": LiquidationEvent,
    "funding": FundingEvent,
    "open_interest": OpenInterestEvent,
    "fx_rate": FxRateEvent,
}


def parse_market_event(value: dict) -> MarketEvent:
    """Parse one provider-neutral event without inferring missing provenance."""
    if not isinstance(value, dict):
        raise ValueError("market event must be an object")
    event_type = value.get("event_type")
    model = _EVENT_MODELS.get(event_type)
    if model is None:
        raise ValueError(f"unsupported market event type: {event_type}")
    return model.model_validate(value)
