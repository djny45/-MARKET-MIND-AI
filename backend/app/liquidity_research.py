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


def _component_available(payload: dict[str, Any] | None) -> bool:
    return bool(payload) and str(payload.get("status") or "unavailable") != "unavailable"


def _quality_row(
    component: str,
    payload: dict[str, Any] | None,
    *,
    event_time: str | None = None,
) -> dict[str, Any]:
    """Describe provenance without upgrading a REST snapshot to a live feed."""
    payload = payload or {}
    return {
        "component": component,
        "available": _component_available(payload),
        "source": payload.get("source"),
        "status": str(payload.get("status") or "unavailable"),
        "event_time": event_time if event_time is not None else payload.get("event_time"),
        "retrieved_at": payload.get("retrieved_at"),
        "observation_type": payload.get("observation_type", "provider_reported"),
        "reason": payload.get("reason"),
    }


def build_derivatives_snapshot(
    *,
    symbol: str,
    funding_payload: dict[str, Any] | None,
    funding_history_payload: dict[str, Any] | None,
    liquidation_payload: dict[str, Any] | None,
    hyperliquid_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble funding, open-interest and liquidation research observations.

    This function performs no network I/O. Callers supply provider payloads
    from the existing exchange-intelligence adapters, so tests remain
    deterministic and every value keeps its provider/status/timestamp.
    """
    normalized = symbol.strip().upper()
    funding_available = _component_available(funding_payload)
    history_available = _component_available(funding_history_payload) and bool(
        (funding_history_payload or {}).get("observations")
    )
    liquidations_available = _component_available(liquidation_payload)
    hyperliquid_available = _component_available(hyperliquid_payload)

    funding = {
        "available": funding_available,
        "status": str((funding_payload or {}).get("status") or "unavailable"),
        "source": (funding_payload or {}).get("source"),
        "symbol": (funding_payload or {}).get("symbol", normalized),
        "funding_rate": (funding_payload or {}).get("funding_rate") if funding_available else None,
        "funding_time": (funding_payload or {}).get("funding_time") if funding_available else None,
        "open_interest_usd": (
            (funding_payload or {}).get("open_interest_usd") if funding_available else None
        ),
        "open_interest_time": (
            (funding_payload or {}).get("open_interest_time") if funding_available else None
        ),
        "retrieved_at": (funding_payload or {}).get("retrieved_at"),
        "observation_type": "provider_reported",
        "reason": (funding_payload or {}).get("reason"),
    }

    history_rows = list((funding_history_payload or {}).get("observations") or [])
    funding_history = {
        "available": history_available,
        "status": str((funding_history_payload or {}).get("status") or "unavailable"),
        "source": (funding_history_payload or {}).get("source"),
        "symbol": (funding_history_payload or {}).get("symbol", normalized),
        "observations": history_rows if history_available else [],
        "count": len(history_rows) if history_available else 0,
        "retrieved_at": (funding_history_payload or {}).get("retrieved_at"),
        "observation_type": "provider_reported",
        "reason": (funding_history_payload or {}).get("reason"),
    }

    events = list((liquidation_payload or {}).get("events") or [])
    by_side: dict[str, dict[str, float | int]] = {}
    total_notional = 0.0
    for event in events:
        notional = event.get("notional")
        if isinstance(notional, (int, float)):
            total_notional += float(notional)
        side = str(event.get("side") or "unknown").lower()
        row = by_side.setdefault(side, {"count": 0, "notional": 0.0})
        row["count"] = int(row["count"]) + 1
        if isinstance(notional, (int, float)):
            row["notional"] = float(row["notional"]) + float(notional)
    liquidations = {
        "available": liquidations_available,
        "status": str((liquidation_payload or {}).get("status") or "unavailable"),
        "source": (liquidation_payload or {}).get("source"),
        "inst_family": (liquidation_payload or {}).get("inst_family"),
        "events": events if liquidations_available else [],
        "count": len(events) if liquidations_available else 0,
        "retrieved_at": (liquidation_payload or {}).get("retrieved_at"),
        "observation_type": "provider_reported",
        "reason": (liquidation_payload or {}).get("reason"),
        "derived_summary": {
            "observation_type": "derived_from_provider_events",
            "total_notional": round(total_notional, 6) if liquidations_available else None,
            "by_side": by_side if liquidations_available else {},
        },
    }

    hyperliquid = {
        "available": hyperliquid_available,
        "status": str((hyperliquid_payload or {}).get("status") or "unavailable"),
        "source": (hyperliquid_payload or {}).get("source"),
        "symbol": (hyperliquid_payload or {}).get("symbol"),
        "funding_rate": (
            (hyperliquid_payload or {}).get("funding_rate") if hyperliquid_available else None
        ),
        "open_interest_base": (
            (hyperliquid_payload or {}).get("open_interest_base")
            if hyperliquid_available else None
        ),
        "open_interest_usd": (
            (hyperliquid_payload or {}).get("open_interest_usd")
            if hyperliquid_available else None
        ),
        "mark_price": (
            (hyperliquid_payload or {}).get("mark_price") if hyperliquid_available else None
        ),
        "event_time": (hyperliquid_payload or {}).get("event_time"),
        "retrieved_at": (hyperliquid_payload or {}).get("retrieved_at"),
        "reason": (hyperliquid_payload or {}).get("reason"),
        "observation_type": "provider_reported_with_derived_usd",
        "derived_fields": ["open_interest_usd"],
    }

    available_components = [
        name for name, available in (
            ("funding", funding_available),
            ("funding_history", history_available),
            ("liquidations", liquidations_available),
            ("hyperliquid", hyperliquid_available),
        ) if available
    ]
    unavailable_components = [
        name for name in ("funding", "funding_history", "liquidations", "hyperliquid")
        if name not in available_components
    ]
    quality = [
        _quality_row(
            "funding", funding_payload,
            event_time=(funding_payload or {}).get("funding_time"),
        ),
        _quality_row(
            "open_interest", funding_payload,
            event_time=(funding_payload or {}).get("open_interest_time"),
        ),
        _quality_row("funding_history", funding_history_payload),
        _quality_row("liquidations", liquidation_payload),
        _quality_row("hyperliquid", hyperliquid_payload),
    ]

    return {
        "symbol": normalized,
        "generated_at": utc_now(),
        "status": "historical" if available_components else "unavailable",
        "status_label": "HISTORICAL" if available_components else "UNAVAILABLE",
        "funding": funding,
        "funding_history": funding_history,
        "liquidations": liquidations,
        "hyperliquid": hyperliquid,
        "quality": quality,
        "data_classes": {
            "observed": available_components,
            "derived": [
                name for name, include in (
                    ("liquidations.derived_summary", liquidations_available),
                    ("hyperliquid.open_interest_usd", hyperliquid_available),
                ) if include
            ],
            "unavailable": unavailable_components,
        },
        "sources": {
            "funding": funding.get("source"),
            "funding_history": funding_history.get("source"),
            "liquidations": liquidations.get("source"),
            "hyperliquid": hyperliquid.get("source"),
        },
        "data_note": (
            "Funding, open interest and liquidation values are public REST "
            "observations, not live streams. Derived fields are named explicitly. "
            "No forecast, recommendation or execution instruction is produced."
        ),
        "research_only": True,
        "predictions": [],
        "recommendations": [],
        "broker_execution": False,
        "real_money": False,
        "order_routing": False,
    }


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