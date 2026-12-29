"""Five-market data-health observability & research-ops API (Issue #138).

Covers US, India, Forex, Crypto, and Commodities (including Gold, Silver, Crude).
Strict honesty rules:
- Status is strictly one of LIVE, DELAYED, HISTORICAL, SYNTHETIC, UNAVAILABLE.
- Historical, synthetic, or unavailable feeds are NEVER promoted to LIVE.
- Unsupported capabilities explicitly report UNAVAILABLE.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .orderflow_ingestion import (
    compute_tpo_profile,
    compute_volume_profile,
    validate_orderflow_stream,
)

VALID_STATUSES = frozenset({"LIVE", "DELAYED", "HISTORICAL", "SYNTHETIC", "UNAVAILABLE"})

FIVE_MARKET_CATALOG: tuple[dict[str, str], ...] = (
    {"market": "US", "instrument": "SPX", "provider": "yahoo_finance"},
    {"market": "US", "instrument": "AAPL", "provider": "yahoo_finance"},
    {"market": "India", "instrument": "NIFTY50", "provider": "nse_bhavcopy_and_yahoo"},
    {"market": "India", "instrument": "SENSEX", "provider": "yahoo_finance"},
    {"market": "Forex", "instrument": "USDINR", "provider": "yahoo_finance"},
    {"market": "Forex", "instrument": "EURUSD", "provider": "yahoo_finance"},
    {"market": "Crypto", "instrument": "BTCUSDT", "provider": "binance_public_and_kraken"},
    {"market": "Crypto", "instrument": "ETHUSDT", "provider": "binance_public_and_kraken"},
    {"market": "Commodities", "instrument": "XAUUSD", "provider": "yahoo_finance"},
    {"market": "Commodities", "instrument": "XAGUSD", "provider": "yahoo_finance"},
    {"market": "Commodities", "instrument": "CL=F", "provider": "yahoo_finance"},
)

router = APIRouter(tags=["research-operations"])


def _parse_optional_iso(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def build_five_market_health_report(
    observations: list[dict[str, Any]] | None = None,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build an honest 5-market health report across US, India, Forex, Crypto, Commodities."""
    current = now if now is not None else datetime.now(timezone.utc)
    by_instrument = {
        str(obs.get("instrument") or "").strip().upper(): obs
        for obs in (observations or [])
        if isinstance(obs, dict) and obs.get("instrument")
    }

    entries: list[dict[str, Any]] = []
    covered_markets: set[str] = set()
    for spec in FIVE_MARKET_CATALOG:
        sym = spec["instrument"]
        obs = by_instrument.get(sym)
        if obs is None:
            entries.append({
                "market": spec["market"],
                "instrument": sym,
                "provider": spec["provider"],
                "status": "UNAVAILABLE",
                "event_time": None,
                "receive_time": None,
                "age_seconds": None,
                "last_success": None,
                "last_error": "no_observation_recorded",
                "reconnect_count": 0,
                "coverage": "unobserved",
            })
            continue

        raw_status = str(obs.get("status") or "UNAVAILABLE").strip().upper()
        if raw_status not in VALID_STATUSES:
            raw_status = "UNAVAILABLE"
        # Never promote historical or synthetic observations to LIVE
        if obs.get("is_historical") is True and raw_status == "LIVE":
            raw_status = "HISTORICAL"
        if obs.get("is_synthetic") is True or obs.get("demo_mode") is True:
            raw_status = "SYNTHETIC"

        ev_dt = _parse_optional_iso(obs.get("event_time"))
        rx_dt = _parse_optional_iso(obs.get("receive_time"))
        age = round(max(0.0, (current - ev_dt).total_seconds()), 2) if ev_dt is not None else None
        if raw_status == "LIVE" and (ev_dt is None or (age is not None and age > 120.0)):
            raw_status = "DELAYED"

        if raw_status in {"LIVE", "DELAYED", "HISTORICAL"}:
            covered_markets.add(spec["market"])

        entries.append({
            "market": spec["market"],
            "instrument": sym,
            "provider": str(obs.get("provider") or spec["provider"]),
            "status": raw_status,
            "event_time": ev_dt.isoformat().replace("+00:00", "Z") if ev_dt else None,
            "receive_time": rx_dt.isoformat().replace("+00:00", "Z") if rx_dt else None,
            "age_seconds": age,
            "last_success": obs.get("last_success"),
            "last_error": obs.get("last_error"),
            "reconnect_count": int(obs.get("reconnect_count") or 0),
            "coverage": "observed" if raw_status != "UNAVAILABLE" else "unobserved",
        })

    return {
        "generated_at": current.isoformat().replace("+00:00", "Z"),
        "markets": ["US", "India", "Forex", "Crypto", "Commodities"],
        "covered_markets": sorted(covered_markets),
        "instrument_count": len(entries),
        "instruments": entries,
        "research_only": True,
        "broker_execution": False,
    }


class ValidateOrderFlowRequest(BaseModel):
    expected_instrument: str = Field(..., min_length=1, max_length=32)
    events: list[dict[str, Any]] = Field(default_factory=list)
    max_stale_seconds: float = Field(default=30.0, gt=0)
    max_future_skew_seconds: float = Field(default=5.0, gt=0)


class ProfileRequest(BaseModel):
    trades: list[dict[str, Any]] = Field(default_factory=list)
    bars: list[dict[str, Any]] = Field(default_factory=list)
    tick_size: float = Field(default=1.0, gt=0)


@router.get("/api/research-ops/five-market-health")
def api_five_market_health():
    return build_five_market_health_report()


@router.post("/api/research-ops/orderflow/validate")
def api_validate_orderflow(req: ValidateOrderFlowRequest):
    try:
        return validate_orderflow_stream(
            req.events,
            expected_instrument=req.expected_instrument,
            max_stale_seconds=req.max_stale_seconds,
            max_future_skew_seconds=req.max_future_skew_seconds,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/research-ops/orderflow/profile")
def api_orderflow_profile(req: ProfileRequest):
    try:
        out: dict[str, Any] = {"research_only": True, "dom_heatmap_status": "UNAVAILABLE"}
        if req.trades:
            out["volume_profile"] = compute_volume_profile(req.trades, tick_size=req.tick_size)
        if req.bars:
            out["tpo_profile"] = compute_tpo_profile(req.bars, tick_size=req.tick_size)
        if not req.trades and not req.bars:
            raise ValueError("Provide trades or bars")
        return out
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
