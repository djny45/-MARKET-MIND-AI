"""Operational probes: /api/health and /api/ready.

Extracted from ``main.py`` without changing paths, response shapes,
status codes, or fail-closed behaviour (same following-the-terminal_routes
pattern). Function names are preserved, so OpenAPI operation IDs are
unchanged. Middleware exemptions for these paths are keyed on the URL
paths, which are unchanged.

Note: the ``paper_trading_simulated`` value below is preserved verbatim
from main.py at extraction time. Correcting it is PR #193's job; that PR
rebases onto this extraction and applies its change here.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from . import market_store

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
        # no real money moves. The virtual simulation that is actually running is
        # reported separately as `paper_trading_simulated`, and /api/health carries
        # the live paper-engine state.
        "execution": {
            "paper_trading": False,
            "broker_execution": False,
            "paper_trading_simulated": True,
            "real_money": False,
        },
    }
    if not ready:
        raise HTTPException(status_code=503, detail={
            "status": "not_ready", "checks": checks,
        })
    return result
