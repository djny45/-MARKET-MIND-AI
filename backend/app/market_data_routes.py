"""Market-data stored-data routes: validate / overview / lineage.

Extracted from ``main.py`` without changing paths, request/response
shapes, status codes, or validation behaviour (following the
operational_routes pattern). Function and model names are preserved, so
OpenAPI operation IDs and direct-import consumers are unaffected apart
from the module path.
"""
from __future__ import annotations

import os
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import market_store
from .market_data_validation import validate_market_data_payload
from .multi_timeframe import SUPPORTED_INTERVALS

router = APIRouter()


class MarketDataValidationRequest(BaseModel):
    payload: Any


@router.post("/api/market-data/validate")
def validate_market_data(request: MarketDataValidationRequest):
    """Return a structural validation report for a supplied market-data payload."""
    return validate_market_data_payload(request.payload)


@router.get("/api/market-data/overview")
def market_data_overview(limit: int = 200):
    """Summarize locally stored instrument and timeframe coverage."""
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 500")
    return market_store.get_market_overview(limit)


@router.get("/api/market-data/lineage")
def market_data_lineage(symbol: str, interval: str = "1h", limit: int = 5000):
    """Summarize stored observations by source and status."""
    if not symbol.strip() or len(symbol) > 32:
        raise HTTPException(status_code=400, detail="symbol must contain 1 to 32 characters")
    if interval not in SUPPORTED_INTERVALS:
        raise HTTPException(status_code=400, detail="interval must be one of 15m,1h,4h,1d")
    if limit < 1 or limit > 5000:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 5000")
    return market_store.get_data_lineage(symbol, interval, limit)


@router.get("/api/market-data/history/tejhq")
def market_history_tejhq(
    symbols: str,
    start: date,
    end: date,
    fallback: bool = True,
):
    """Historical NSE EOD OHLCV from TejHQ, validated, stored and optionally
    re-served from NSE bhavcopy when TejHQ is unavailable.

    HISTORICAL research data only. Never live quotes, never execution-grade.
    """
    from .tejhq_history import TejHQError, fetch_history

    env = os.environ
    symbol_list = [item.strip() for item in symbols.split(",") if item.strip()]
    if not symbol_list:
        raise HTTPException(status_code=400, detail="symbols must contain at least one ticker")
    if len(symbol_list) > 25:
        raise HTTPException(status_code=400, detail="at most 25 symbols per request")
    if start > end:
        raise HTTPException(status_code=400, detail="start must be before end")
    if (end - start).days > 3650:
        raise HTTPException(status_code=400, detail="range exceeds 10 years")

    try:
        result = fetch_history(
            symbol_list,
            start,
            end,
            api_key=env.get("TEJHQ_API_KEY") or None,
            allow_bhavcopy_fallback=fallback,
            include_bars=env.get("MARKET_HISTORY_INCLUDE_BARS", "1") == "1",
        )
    except TejHQError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    return result


@router.get("/api/quant/delta-hedging")
def delta_hedging_research(
    concept: str = "gamma_theta",
    spot: float = 100.0,
    strike: float = 100.0,
    years: float = 0.25,
    rate: float = 0.05,
    implied_vol: float = 0.25,
    realised_vol: float | None = None,
    position: int = 1,
    is_call: bool = True,
    fee_bps: float = 2.0,
    slippage_bps: float = 1.0,
    paths: int = 200,
    seed: int = 7,
    frequency: str = "daily",
):
    """Research-only delta-hedging calculations (never orders or execution)."""
    from . import delta_hedging as dh

    if realised_vol is None:
        realised_vol = implied_vol
    if position not in (-1, 1):
        raise HTTPException(status_code=400, detail="position must be +1 (long) or -1 (short)")
    if spot <= 0 or strike <= 0 or years <= 0 or implied_vol <= 0 or realised_vol <= 0:
        raise HTTPException(status_code=400, detail="spot, strike, years and volatilities must be positive")
    core = dict(
        spot=spot,
        strike=strike,
        years=years,
        rate=rate,
        implied_vol=implied_vol,
        realised_vol=realised_vol,
        position=position,
    )
    costs = dict(fee_bps=fee_bps, slippage_bps=slippage_bps)
    try:
        if concept == "gamma_theta":
            return dh.gamma_theta_pnl(**core)
        if concept == "breakeven":
            return dh.breakeven_volatility(**core, **costs)
        if concept == "discrete_hedging":
            return dh.discrete_hedging_simulation(
                **core,
                is_call=is_call,
                **costs,
                paths=paths,
                seed=seed,
                frequencies=("daily", "hourly", "30min", "15min", "event_driven"),
            )
        if concept == "pnl_distribution":
            return dh.hedged_pnl_distribution(
                **core, is_call=is_call, **costs, paths=paths, seed=seed, frequency=frequency
            )
        if concept == "verification":
            return dh.verify_simulation_identity(
                **core, is_call=is_call, **costs, paths=paths, seed=seed, frequency=frequency
            )
        if concept == "dollar_gamma":
            chain = [
                {"strike": strike * 0.9, "years_to_expiry": years, "is_call": True, "implied_vol": implied_vol},
                {"strike": strike, "years_to_expiry": years, "is_call": True, "implied_vol": implied_vol},
                {"strike": strike * 1.1, "years_to_expiry": years, "is_call": False, "implied_vol": implied_vol},
            ]
            return dh.dollar_gamma(spot=spot, rate=rate, chain=chain)
        raise HTTPException(status_code=400, detail=f"unknown concept: {concept}")
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


class MarketStructurePipelineRequest(BaseModel):
    events: list[dict[str, Any]]
    max_age_seconds: int = 300
    depth_bps: float = 100.0


@router.post("/api/market-data/structure-pipeline")
def analyze_market_structure_pipeline(request: MarketStructurePipelineRequest):
    """Run deterministic Tredye-inspired market structure replay & analytics on supplied events."""
    from .env_validation import attested_data_sources
    from .market_structure_pipeline import run_market_structure_pipeline

    try:
        return run_market_structure_pipeline(
            request.events,
            max_age_seconds=request.max_age_seconds,
            depth_bps=request.depth_bps,
            attested_sources=attested_data_sources(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
