"""Catalog routes: markets / capabilities / instruments / instrument-master.

Extracted from ``main.py`` without changing paths, request/response
shapes, status codes, validation, or error mapping (following the
operational_routes / market_data_routes / market_audit_routes /
registry_routes pattern). Function and model names are preserved, so
OpenAPI operation IDs and direct-import consumers are unaffected apart
from the module path. No quote data is implied by these reference
catalogues.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .instrument_master import (
    register_provider_identifier,
    search_instrument_master,
    sync_reference_catalogue,
)
from .instruments import search_instruments
from .markets import market_catalog
from .pipeline import system_capabilities

router = APIRouter()


class ProviderIdentifierRequest(BaseModel):
    instrument_id: str = Field(min_length=1, max_length=128)
    provider: str = Field(min_length=1, max_length=128)
    venue: str = Field(min_length=1, max_length=128)
    external_id: str = Field(min_length=1, max_length=128)
    identifier_type: str = Field(default="provider_symbol", min_length=1, max_length=128)


@router.get("/api/markets")
def markets():
    return market_catalog()


@router.get("/api/system/capabilities")
def capabilities():
    return system_capabilities()


@router.get("/api/instruments")
def instruments(q: str = "", market: str | None = None, market_group: str | None = None, limit: int = 30):
    """Search reference instruments by asset class and requested market domain."""
    if market_group is not None and market_group not in {"india", "us", "crypto", "forex"}:
        raise HTTPException(status_code=400, detail="market_group must be one of india,us,crypto,forex")
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 100")
    return search_instruments(q, market, limit, market_group)


@router.get("/api/instrument-master")
def instrument_master(q: str = "", market_group: str | None = None,
                      market: str | None = None, limit: int = 50):
    """Search persistent multi-market reference metadata; no quote data is implied."""
    try:
        sync_reference_catalogue()
        return search_instrument_master(q, market_group, market, limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/instrument-master/identifiers")
def add_provider_identifier(request: ProviderIdentifierRequest):
    """Register a provider-native identifier against a canonical instrument ID."""
    try:
        sync_reference_catalogue()
        return register_provider_identifier(
            request.instrument_id, request.provider, request.venue,
            request.external_id, request.identifier_type,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
