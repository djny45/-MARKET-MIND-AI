"""Terminal market-data routes.

Extracted from ``main.py`` without changing paths, response shapes or
fail-closed behaviour. The legacy `/api/terminal/four-market` aliases remain
registered alongside the five-market names.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from .authorization import require_role as require_sensitive_role
from .env_validation import attested_data_sources
from .four_market_bars import (
    IngestionError as FourMarketIngestionError,
    ingest_bars as ingest_four_market_bars,
    interval_support as four_market_interval_support,
)
from .four_market_terminal import (
    cached_terminal_snapshot,
    clear_cache as clear_terminal_cache,
    summarize_terminal,
)
from .instrument_master import search_instrument_master, sync_reference_catalogue
from .market_quotes import MARKET_GROUPS as TERMINAL_MARKET_GROUPS, freshness_legend
from .provider_adapters import adapter_manifest
from .provider_policy import LIMITER as PROVIDER_LIMITER
from . import market_store

router = APIRouter()


def require_user_role(required: str):
    """FastAPI dependency enforcing a minimum role when user auth is enabled."""
    return require_sensitive_role(required)


@router.get("/api/terminal/five-market")
@router.get("/api/terminal/four-market")  # Backward-compatible legacy route.
def four_market_terminal(markets: str | None = None, symbols: str | None = None,
                          refresh: bool = False):
 """Assemble verified quotes for the five research markets as one board.

 Each quote carries its own source, event timestamp, retrieval time and a
 status label bound to operator attestation. A provider failure becomes an
 explicit UNAVAILABLE row: no price is fabricated, interpolated or cached
 from a previous response.
 """
 requested = None
 if markets:
  requested = [part.strip().lower() for part in markets.split(",") if part.strip()]
  invalid = [group for group in requested if group not in TERMINAL_MARKET_GROUPS]
  if invalid:
   raise HTTPException(status_code=400, detail=(
    "markets must be a comma-separated subset of " + ",".join(TERMINAL_MARKET_GROUPS)
   ))
 symbol_map: dict[str, list[str]] | None = None
 if symbols:
  symbol_map = {}
  for entry in symbols.split(","):
   pair = entry.strip()
   if not pair:
    continue
   if ":" not in pair:
    raise HTTPException(status_code=400,
     detail="symbols must use market:SYMBOL form, e.g. us:AAPL,india:RELIANCE")
   group, symbol = (part.strip() for part in pair.split(":", 1))
   if group not in TERMINAL_MARKET_GROUPS:
    raise HTTPException(status_code=400, detail=f"unsupported market group: {group}")
   if not symbol:
    raise HTTPException(status_code=400, detail="symbol cannot be blank")
   symbol_map.setdefault(group, []).append(symbol)
  if sum(len(values) for values in symbol_map.values()) > 40:
   raise HTTPException(status_code=400, detail="at most 40 symbols may be requested")
 try:
  sync_reference_catalogue()
  catalogue = search_instrument_master(limit=200)["instruments"]
 except Exception as exc:  # noqa: BLE001 - surfaced, never silent
  raise HTTPException(status_code=503, detail=(
   "instrument master unavailable; refusing to serve an unverified board: "
   + str(exc)
  )) from exc
 snapshot = cached_terminal_snapshot(
  catalogue, market_groups=requested, symbols=symbol_map,
  attested_sources=attested_data_sources(),
  ttl_seconds=0 if refresh else 15.0,
 )
 return snapshot

@router.get("/api/terminal/five-market/summary")
@router.get("/api/terminal/four-market/summary")  # Backward-compatible legacy route.
def four_market_terminal_summary():
 """Compact per-market freshness summary for the terminal header strip."""
 try:
  sync_reference_catalogue()
  catalogue = search_instrument_master(limit=200)["instruments"]
 except Exception as exc:  # noqa: BLE001
  raise HTTPException(status_code=503, detail=(
   "instrument master unavailable: " + str(exc)
  )) from exc
 snapshot = cached_terminal_snapshot(
  catalogue, attested_sources=attested_data_sources(),
 )
 return summarize_terminal(snapshot)

@router.get("/api/terminal/providers")
def four_market_providers():
 """Declared capabilities of the five market adapters and the label legend."""
 return {
  "providers": adapter_manifest(),
  "legend": freshness_legend(),
  "market_groups": list(TERMINAL_MARKET_GROUPS),
  "attested_sources": sorted(attested_data_sources()),
  "credentials_required": any(item["credentials_required"] for item in adapter_manifest()["adapters"]),
  "execution": {"paper_trading": False, "broker_execution": False, "real_money": False},
 }

@router.post("/api/terminal/cache/clear")
def clear_four_market_cache(_principal: Any = Depends(require_user_role("operator"))):
 """Force the next terminal request to re-fetch from providers."""
 clear_terminal_cache()
 return {"cleared": True}


@router.get("/api/terminal/bars/intervals")
def terminal_bar_intervals(market_group: str | None = None):
 """Declare which candle intervals each market adapter can actually supply."""
 if market_group is None:
  return {"intervals": [four_market_interval_support(group)
                        for group in ("us", "india", "forex", "crypto")],
          "supported": ["15m", "1h", "4h", "1d"]}
 try:
  return four_market_interval_support(market_group)
 except ValueError as exc:
  raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/terminal/bars/ingest")
def terminal_ingest_bars(symbol: str, market_group: str,
                          interval: str = "1d", limit: int = 100,
                          venue: str = "", fallback: bool = True):
 """Fetch and persist normalized OHLCV bars for one four-market instrument.

 The response carries full provenance: source, status label, event and
 retrieval timestamps, exchange timezone and any provider warnings. No bar is
 fabricated; an unusable provider response raises an explicit 502.

 ``fallback=true`` (default) allows the verified public backup adapters in
 ``public_data_backups`` to be used when the primary provider fails. The
 response always names the source that actually produced the bars.
 """
 try:
  result = ingest_four_market_bars(
   symbol, market_group, interval, limit, venue, allow_fallback=fallback,
  )
 except (ValueError, FourMarketIngestionError) as exc:
  raise HTTPException(status_code=400, detail=str(exc)) from exc
 except Exception as exc:  # noqa: BLE001 - provider failures are surfaced
  raise HTTPException(status_code=502, detail=(
   "four-market provider unavailable or returned invalid data: " + str(exc)
  )) from exc
 result["requested"] = {
  "symbol": symbol, "market_group": market_group,
  "interval": interval, "limit": limit, "venue": venue or None,
  "fallback": fallback,
 }
 return result


@router.get("/api/terminal/bars/analytics")
def terminal_bar_analytics(symbol: str, interval: str = "1d", limit: int = 200):
    """Volume and volatility summary from stored bars, using existing indicators."""
    from .indicators import realized_volatility

    if not symbol.strip() or len(symbol) > 32:
        raise HTTPException(status_code=400, detail="symbol must contain 1 to 32 characters")
    if interval not in ("15m", "1h", "4h", "1d"):
        raise HTTPException(status_code=400, detail="interval must be one of 15m,1h,4h,1d")
    if not 1 <= limit <= 5000:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 5000")
    history = market_store.get_bars(symbol, interval, limit)
    closes = [bar["close"] for bar in history["bars"] if bar.get("close")]
    volumes = [bar["volume"] for bar in history["bars"] if bar.get("volume")]
    average_volume = sum(volumes) / len(volumes) if volumes else None
    return {
        "symbol": symbol.upper(), "interval": interval,
        "observation_count": history["count"],
        "source": history["source"], "status": history["status"],
        "realized_volatility": realized_volatility(closes) if len(closes) >= 2 else None,
        "average_volume": average_volume,
        "max_volume": max(volumes) if volumes else None,
        "volume_note": (
            "Volume=0 may mean the provider did not supply volume. "
            "Realized volatility is descriptive, not a forecast."
        ),
        "execution": {"broker_execution": False, "real_money": False},
    }


@router.get("/api/terminal/bars/history")
def terminal_bar_history(symbol: str, interval: str = "1d", limit: int = 500):
 """Read stored OHLCV bars with source/status provenance for the terminal chart."""
 if not symbol.strip() or len(symbol) > 32:
  raise HTTPException(status_code=400, detail="symbol must contain 1 to 32 characters")
 if interval not in ("15m", "1h", "4h", "1d"):
  raise HTTPException(status_code=400, detail="interval must be one of 15m,1h,4h,1d")
 if not 1 <= limit <= 5000:
  raise HTTPException(status_code=400, detail="limit must be between 1 and 5000")
 payload = market_store.get_bars(symbol, interval, limit)
 payload["data_status_labels"] = ["LIVE", "DELAYED", "HISTORICAL", "SYNTHETIC", "UNAVAILABLE"]
 payload["execution"] = {
  "paper_trading": False, "broker_execution": False, "real_money": False,
 }
 return payload


@router.get("/api/terminal/provider-policy")
def terminal_provider_policy():
 """Declared rate-limit, cache and retry policy. Never claims limit bypass."""
 return PROVIDER_LIMITER.status()



@router.get("/api/terminal/binance/capabilities")
def terminal_binance_capabilities():
    """Read-only Binance Spot + USD-M Futures capability manifest (separate from CoinGecko)."""
    from .binance_market_adapter import binance_market_capabilities

    return binance_market_capabilities()


@router.get("/api/terminal/binance/spot/{symbol}")
def terminal_binance_spot(symbol: str, interval: str = "1h"):
    """Read-only Binance Spot market snapshot (ticker + BBO)."""
    from .binance_market_adapter import BinancePublicMarketAdapter

    adapter = BinancePublicMarketAdapter()
    attested = attested_data_sources()
    try:
        ticker = adapter.fetch_ticker(symbol, market_type="spot", attested_sources=attested)
        bbo = adapter.fetch_book_ticker(symbol, market_type="spot", attested_sources=attested)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "venue": "Binance Spot",
        "interval": interval,
        "ticker": ticker,
        "book_ticker": bbo,
        "separate_from_coingecko": True,
        "execution": {"broker_execution": False, "real_money": False},
    }


@router.get("/api/terminal/binance/futures/{symbol}")
def terminal_binance_futures(symbol: str):
    """Read-only Binance USD-M Futures snapshot (ticker + mark/funding + open interest)."""
    from .binance_market_adapter import BinancePublicMarketAdapter

    adapter = BinancePublicMarketAdapter()
    attested = attested_data_sources()
    try:
        ticker = adapter.fetch_ticker(symbol, market_type="usdm_futures", attested_sources=attested)
        mark_funding = adapter.fetch_futures_mark_and_funding(symbol, attested_sources=attested)
        open_interest = adapter.fetch_futures_open_interest(symbol, attested_sources=attested)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "venue": "Binance USD-M Futures",
        "ticker": ticker,
        "mark_and_funding": mark_funding,
        "open_interest": open_interest,
        "separate_from_coingecko": True,
        "execution": {"broker_execution": False, "real_money": False},
    }
