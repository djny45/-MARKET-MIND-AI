"""Assemble provider-observed liquidity snapshots for the research terminal.

Crypto depth/trades come from the public Binance WebSocket feeds. If that depth
stream is unavailable, an OKX public REST snapshot may be used and is labelled
HISTORICAL. Non-crypto assets return their provider quote only; no synthetic
order book, heatmap, trade stream, or liquidity value is created.
"""
from __future__ import annotations

from typing import Any, Iterable

from .instruments import INSTRUMENTS
from .liquidity_engine import (
    order_book_metrics,
    research_observations,
    trade_metrics,
    unavailable_component,
    utc_now,
)
from .provider_adapters import ADAPTERS


_OKX_SYMBOLS = {
    "BTCUSDT": "BTC-USDT",
    "ETHUSDT": "ETH-USDT",
    "SOLUSDT": "SOL-USDT",
    "BNBUSDT": "BNB-USDT",
}


def okx_symbol_for(symbol: str) -> str | None:
    return _OKX_SYMBOLS.get(symbol.strip().upper())


def instrument_for(symbol: str) -> dict[str, Any] | None:
    normalized = symbol.strip().upper()
    for item in INSTRUMENTS:
        if item["symbol"] == normalized:
            return item
    return None


def provider_quote(symbol: str, market_group: str, *, attested_sources: Iterable[str] = ()) -> dict[str, Any] | None:
    """Fetch a provider-labelled quote; returns None only for unknown groups."""
    adapter = ADAPTERS.get(market_group)
    if adapter is None:
        return None
    meta = instrument_for(symbol) or {
        "symbol": symbol.strip().upper(),
        "name": symbol.strip().upper(),
        "market": market_group,
        "venue": "UNKNOWN",
        "currency": "USD",
        "instrument_id": None,
    }
    quote = adapter.fetch_quote(
        symbol=meta["symbol"],
        name=meta["name"],
        asset_class=meta["market"],
        exchange=meta["venue"],
        currency=meta["currency"],
        attested_sources=attested_sources,
        instrument_id=meta["instrument_id"],
    )
    return quote.to_payload()


def _depth_component(
    payload: dict[str, Any] | None,
    *,
    depth_levels: int,
    heatmap_bins: int,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if not payload:
        return unavailable_component("Order-book depth source is not configured."), None
    bids = payload.get("bids") or []
    asks = payload.get("asks") or []
    if not bids or not asks:
        return {
            **unavailable_component(payload.get("warning") or payload.get("reason") or "No order-book levels available."),
            "source": payload.get("source"),
            "retrieved_at": payload.get("last_message_at") or payload.get("retrieved_at"),
            "age_seconds": payload.get("age_seconds"),
        }, None
    try:
        metrics = order_book_metrics(
            bids,
            asks,
            depth_levels=depth_levels,
            heatmap_bins=heatmap_bins,
        )
    except ValueError as exc:
        return {
            **unavailable_component(f"Order-book validation failed: {exc}"),
            "source": payload.get("source"),
        }, None
    status = str(payload.get("status") or "historical")
    return {
        "available": True,
        "status": status,
        "source": payload.get("source"),
        "exchange": payload.get("exchange"),
        "feed_connected": payload.get("feed_connected"),
        "last_update_id": payload.get("last_update_id"),
        "retrieved_at": payload.get("last_message_at") or payload.get("retrieved_at"),
        "age_seconds": payload.get("age_seconds"),
        "freshness_threshold_seconds": payload.get("freshness_threshold_seconds"),
        "warning": payload.get("warning"),
        "bids": bids[:depth_levels],
        "asks": asks[:depth_levels],
        "metrics": metrics,
    }, metrics


def _trade_component(payload: dict[str, Any] | None, *, price_tick: float) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if not payload:
        return unavailable_component("Trade-stream source is not configured."), None
    trades = payload.get("trades") or []
    if not trades:
        return {
            **unavailable_component(payload.get("warning") or "No trade prints available."),
            "source": payload.get("source"),
            "last_message_at": payload.get("last_message_at"),
            "age_seconds": payload.get("age_seconds"),
        }, None
    try:
        summary = trade_metrics(trades, price_tick=price_tick)
    except ValueError as exc:
        return {
            **unavailable_component(f"Trade-stream validation failed: {exc}"),
            "source": payload.get("source"),
        }, None
    status = str(payload.get("status") or "unavailable")
    return {
        "available": True,
        "status": status,
        "source": payload.get("source"),
        "exchange": payload.get("exchange"),
        "feed_connected": payload.get("feed_connected"),
        "last_message_at": payload.get("last_message_at"),
        "age_seconds": payload.get("age_seconds"),
        "freshness_threshold_seconds": payload.get("freshness_threshold_seconds"),
        "warning": payload.get("warning"),
        "summary": summary,
        "recent": trades[-50:],
    }, summary


def _derived_crypto_quote(
    symbol: str,
    depth: dict[str, Any],
    depth_metrics: dict[str, Any] | None,
    trades: dict[str, Any],
    trade_summary: dict[str, Any] | None,
) -> dict[str, Any] | None:
    if trade_summary:
        source = trades.get("source")
        status = trades.get("status")
        return {
            "symbol": symbol,
            "last": trade_summary["last_price"],
            "timestamp": trade_summary["last_timestamp"],
            "retrieved_at": trades.get("last_message_at"),
            "source": source,
            "status": status,
            "status_label": str(status).upper(),
            "quote_type": "last_trade",
            "change_pct": trade_summary["price_change_pct"],
            "volume": trade_summary["volume"],
            "vwap": trade_summary["vwap"],
            "window": "current_feed_buffer",
        }
    if depth_metrics:
        source = depth.get("source")
        status = depth.get("status")
        return {
            "symbol": symbol,
            "last": depth_metrics["mid_price"],
            "bid": depth_metrics["best_bid"],
            "ask": depth_metrics["best_ask"],
            "timestamp": depth.get("retrieved_at"),
            "retrieved_at": depth.get("retrieved_at"),
            "source": source,
            "status": status,
            "status_label": str(status).upper(),
            "quote_type": "mid",
            "change_pct": None,
            "volume": None,
            "vwap": None,
            "window": "depth_snapshot",
        }
    return None


def build_liquidity_snapshot(
    *,
    symbol: str,
    market_group: str,
    depth_payload: dict[str, Any] | None = None,
    trade_payload: dict[str, Any] | None = None,
    quote_payload: dict[str, Any] | None = None,
    depth_levels: int = 20,
    heatmap_bins: int = 12,
    price_tick: float = 1.0,
) -> dict[str, Any]:
    normalized = symbol.strip().upper()
    group = market_group.strip().lower()
    depth, depth_metrics = _depth_component(
        depth_payload, depth_levels=depth_levels, heatmap_bins=heatmap_bins,
    )
    trades, trade_summary = _trade_component(trade_payload, price_tick=price_tick)

    quote = quote_payload
    if group == "crypto":
        quote = _derived_crypto_quote(normalized, depth, depth_metrics, trades, trade_summary) or quote_payload

    if group != "crypto" and quote:
        overall_status = str(quote.get("status") or "unavailable")
    elif depth_metrics or trade_summary:
        statuses = [item.get("status") for item in (depth, trades) if item.get("available")]
        if "live" in statuses:
            overall_status = "live"
        elif "stale" in statuses:
            overall_status = "stale"
        elif "historical" in statuses:
            overall_status = "historical"
        else:
            overall_status = "unavailable"
    elif quote:
        overall_status = str(quote.get("status") or "unavailable")
    else:
        overall_status = "unavailable"

    research = research_observations(
        symbol=normalized,
        depth_metrics=depth_metrics,
        trade_summary=trade_summary,
        depth_status=depth.get("status", "unavailable"),
        trade_status=trades.get("status", "unavailable"),
    )

    return {
        "symbol": normalized,
        "market_group": group,
        "generated_at": utc_now(),
        "status": overall_status,
        "sources": {
            "depth": depth.get("source"),
            "trades": trades.get("source"),
            "quote": (quote or {}).get("source"),
        },
        "quote": quote,
        "depth": depth,
        "trades": trades,
        "research": research,
        "data_note": (
            "All values are derived from the named provider observations. "
            "No synthetic liquidity, price, volume or signal is generated."
        ),
        "research_only": True,
        "broker_execution": False,
        "real_money": False,
        "order_routing": False,
    }