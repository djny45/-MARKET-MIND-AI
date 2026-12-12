"""Market-data stored-data routes: validate / overview / lineage.

Extracted from ``main.py`` without changing paths, request/response
shapes, status codes, or validation behaviour (following the
operational_routes pattern). Function and model names are preserved, so
OpenAPI operation IDs and direct-import consumers are unaffected apart
from the module path.
"""
from __future__ import annotations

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
