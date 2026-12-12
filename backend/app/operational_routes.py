"""Operational probes and status declarations.

Extracted from ``main.py`` without changing paths, response shapes,
status codes, or fail-closed behaviour (same following-the-terminal_routes
pattern). Function names are preserved, so OpenAPI operation IDs are
unchanged. Middleware exemptions for these paths are keyed on the URL
paths, which are unchanged.

``paper_trading_simulated`` is False: lifespan deliberately never
initialises the paper engine, so claiming a running simulation here
would be false readiness (corrected after the extraction).

``/api/nodes`` and ``/api/brokers/status`` joined this module in a later
slice; both are pure read-only declarations with no state or credentials.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from . import market_store
from .workflow import NODE_TYPES

router = APIRouter()


@router.get("/api/health")
def health():
    return {
        "status": "ok",
        "service": "market-mind-ai",
        "mode": "research-only",
        "paper_trading": False,
        "broker_execution": False,
    }


@router.get("/api/ready")
def readiness():
    """Report whether required local storage is reachable, writable and not full."""
    database = market_store.database_readiness()
    storage = market_store.storage_headroom()
    # Fail closed: only an affirmatively healthy (``ok``) or warning (``low``)
    # storage probe keeps readiness green. ``critical`` and an unverifiable
    # ``unknown`` probe both mean the host cannot prove it has disk headroom, so
    # the service must not advertise itself as ready. ``unknown`` carries the
    # measured filesystem too, so an operator can see which volume failed.
    ready = database["status"] == "ready" and storage["status"] in {"ok", "low"}
    checks = {"database": database, "storage": storage}
    result = {
        "status": "ready" if ready else "not_ready",
        "service": "market-mind-ai",
        "checks": checks,
        # `paper_trading`/`broker_execution` are the stable execution-boundary
        # contract: both stay False because no real order ever reaches a broker and
        # no real money moves. `paper_trading_simulated` must also stay False:
        # lifespan deliberately never initialises the paper engine
        # (app.state.paper_broker/paper_trader = None, routes never registered),
        # so claiming a running simulation here would be false readiness.
        "execution": {
            "paper_trading": False,
            "broker_execution": False,
            "paper_trading_simulated": False,
            "real_money": False,
        },
    }
    if not ready:
        raise HTTPException(status_code=503, detail={
            "status": "not_ready", "checks": checks,
        })
    return result


@router.get("/api/nodes")
def nodes():
    return {"nodes": list(NODE_TYPES.values())}


@router.get("/api/brokers/status")
def broker_connection_status():
    """Declare broker integration posture without storing or accepting secrets.

    Indian brokers require official credentials and approvals not present here.
    This endpoint only reports status and shows clearly labelled sample/historical
    data when no broker is connected. It never receives tokens or credentials.
    """
    return {
        "brokers": [
            {"name": name, "connection": "not_connected",
             "credential_storage": "none", "backend_receives_credentials": False}
            for name in ("fyers", "upstox", "angel_one", "dhan", "zerodha_kite")
        ],
        "mode": "sample_or_historical_data_only",
        "live_broker_data_available": False,
        "sample_data_labelled": True,
        "broker_execution": False,
        "real_money": False,
        "note": (
            "No broker credentials are sent to this backend, stored in shared agent "
            "memory, logged, or exposed in frontend bundles. Broker APIs require "
            "official authorization; no connector is enabled. Public NSE/BSE reference "
            "data from the existing adapter remains clearly attributed."
        ),
    }
