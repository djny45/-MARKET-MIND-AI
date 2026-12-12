"""Market-data ingestion audit route: GET /api/audit/events.

Extracted from ``main.py`` without changing the path, query parameters,
response shape, status codes, or validation behaviour (following the
operational_routes / market_data_routes pattern). The function name is
preserved, so the OpenAPI operation ID is unchanged. Authorization for
this path is keyed on the URL path and is unaffected; note there is a
separate security-audit module (``app.audit_events``) — this module is
only the market-data ingestion audit read route.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from . import market_store
from .multi_timeframe import SUPPORTED_INTERVALS

router = APIRouter()


@router.get("/api/audit/events")
def audit_events(symbol: str | None = None, interval: str | None = None, limit: int = 100):
    """List recent market-data ingestion audit events."""
    if symbol is not None and (not symbol.strip() or len(symbol) > 32):
        raise HTTPException(status_code=400, detail="symbol must contain 1 to 32 characters")
    if interval is not None and (not interval.strip() or interval not in SUPPORTED_INTERVALS):
        raise HTTPException(status_code=400, detail="interval must be one of 15m,1h,4h,1d")
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 500")
    return market_store.get_audit_events(symbol, interval, limit)
