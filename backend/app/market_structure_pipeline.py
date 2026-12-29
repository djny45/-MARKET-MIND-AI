"""Tredye-inspired market structure research pipeline (Issue #114).

Reuses existing MARKET-MIND-AI foundations without duplicating them:
- market_event_schemas.parse_market_event (typed provider-neutral events)
- market_event_replay.validate_event_replay (deterministic replay & gap/stale checks)
- order_book_research.reconstruct_order_book (sequence-checked book reconstruction)
- data_licensing_gate.DataLicensingGate (licensing & live-claim gate)

Standing boundaries:
- Research-only (broker_execution=False, real_money=False).
- No synthetic data presented as live; feed status is never LIVE without
  DataLicensingGate authorization, operator attestation, and passing runtime health.
- Unknown trade side remains unknown; incomplete side classification withholds CVD.
- Cross-venue comparisons reject incompatible symbols, currencies, units, or
  contract types (including gold spot vs reference vs futures vs tokenized PAXG).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Any, Iterable

from .data_licensing_gate import DataLicensingGate
from .market_event_replay import validate_event_replay
from .market_event_schemas import parse_market_event
from .order_book_research import reconstruct_order_book


VALID_CONTRACT_TYPES = frozenset({
    "spot",
    "perpetual",
    "futures",
    "reference",
    "tokenized",
})

#: Canonical gold instrument distinctions so spot, reference, futures, and
#: tokenized gold are never conflated in cross-venue research.
GOLD_INSTRUMENT_CLASSES: dict[str, dict[str, str]] = {
    "XAUUSD_SPOT": {"base": "XAU", "quote": "USD", "unit": "troy_ounce", "contract_type": "spot"},
    "LBMA_GOLD_REF": {"base": "XAU", "quote": "USD", "unit": "troy_ounce", "contract_type": "reference"},
    "COMEX_GC_FUT": {"base": "XAU", "quote": "USD", "unit": "troy_ounce", "contract_type": "futures"},
    "PAXG_USDT": {"base": "PAXG", "quote": "USDT", "unit": "token_oz", "contract_type": "tokenized"},
}


@dataclass(frozen=True)
class CrossVenueObservation:
    provider: str
    venue: str
    instrument_id: str
    base_asset: str
    quote_currency: str
    unit: str
    contract_type: str
    price: float
    event_time: datetime
    received_at: datetime


def compare_cross_venue_observations(
    left: CrossVenueObservation,
    right: CrossVenueObservation,
) -> dict[str, Any]:
    """Compare two venue observations only when symbol, currency, unit, and contract match."""
    reasons: list[str] = []
    if left.contract_type not in VALID_CONTRACT_TYPES or right.contract_type not in VALID_CONTRACT_TYPES:
        reasons.append("Unsupported contract_type in cross-venue comparison")
    if left.base_asset.upper() != right.base_asset.upper():
        reasons.append(f"Base asset mismatch: {left.base_asset} vs {right.base_asset}")
    if left.quote_currency.upper() != right.quote_currency.upper():
        reasons.append(f"Quote currency mismatch: {left.quote_currency} vs {right.quote_currency}")
    if left.unit.strip().lower() != right.unit.strip().lower():
        reasons.append(f"Unit mismatch: {left.unit} vs {right.unit}")
    if left.contract_type != right.contract_type:
        reasons.append(f"Contract type mismatch: {left.contract_type} vs {right.contract_type}")
    if not (math.isfinite(left.price) and left.price > 0 and math.isfinite(right.price) and right.price > 0):
        reasons.append("Non-finite or non-positive price")
    if left.event_time.tzinfo is None or right.event_time.tzinfo is None:
        reasons.append("Timestamps must be timezone-aware")

    base_meta = {
        "left": {
            "provider": left.provider,
            "venue": left.venue,
            "instrument_id": left.instrument_id,
            "contract_type": left.contract_type,
            "quote_currency": left.quote_currency,
            "unit": left.unit,
            "event_time": left.event_time.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if left.event_time.tzinfo else None,
            "received_at": left.received_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if left.received_at.tzinfo else None,
        },
        "right": {
            "provider": right.provider,
            "venue": right.venue,
            "instrument_id": right.instrument_id,
            "contract_type": right.contract_type,
            "quote_currency": right.quote_currency,
            "unit": right.unit,
            "event_time": right.event_time.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if right.event_time.tzinfo else None,
            "received_at": right.received_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if right.received_at.tzinfo else None,
        },
        "research_only": True,
        "broker_execution": False,
        "real_money": False,
    }

    if reasons:
        return {
            **base_meta,
            "compatible": False,
            "status": "UNAVAILABLE",
            "reasons": reasons,
            "spread": None,
            "spread_bps": None,
        }

    spread = round(left.price - right.price, 10)
    mid = (left.price + right.price) / 2.0
    spread_bps = round((spread / mid) * 10_000.0, 4) if mid > 0 else None
    return {
        **base_meta,
        "compatible": True,
        "status": "HISTORICAL",
        "reasons": [],
        "spread": spread,
        "spread_bps": spread_bps,
    }


def _evaluate_feed_status(
    providers: set[str],
    *,
    has_synthetic: bool,
    has_gaps: bool,
    has_stale: bool,
    attested_sources: Iterable[str],
    provider_healthy: bool,
    licensing_gate: DataLicensingGate,
) -> tuple[str, str]:
    if has_synthetic:
        return "SYNTHETIC", "Stream contains synthetic fixture observations; never presented as live"
    if not providers:
        return "UNAVAILABLE", "No valid market events supplied"
    if has_stale or has_gaps:
        return "DEGRADED", "Stream has stale observations or sequence gaps"
    if not provider_healthy:
        return "HISTORICAL", "Runtime provider health check has not passed"
    attested = {s.strip().lower() for s in attested_sources if isinstance(s, str)}
    all_attested = all(p.lower() in attested for p in providers)
    all_licensed = all(bool(licensing_gate.validate(p).get("authorized")) for p in providers)
    if all_attested and all_licensed:
        return "LIVE", "Provider licensed, operator-attested, and runtime health verified"
    return "HISTORICAL", "Operator attestation and licensing authorization required for LIVE status"


def run_market_structure_pipeline(
    events: Iterable[dict[str, Any]],
    *,
    now: datetime | None = None,
    max_age_seconds: int = 300,
    depth_bps: float = 100.0,
    attested_sources: Iterable[str] = (),
    provider_healthy: bool = False,
    licensing_gate: DataLicensingGate | None = None,
) -> dict[str, Any]:
    """Run deterministic replay, orderflow/CVD, book, liquidation, funding & OI analysis."""
    raw_events = list(events)
    reference = datetime.now(timezone.utc) if now is None else now
    replay = validate_event_replay(raw_events, now=reference, max_age_seconds=max_age_seconds)
    parsed = [parse_market_event(item) for item in raw_events]

    providers = {ev.provider for ev in parsed}
    venues = sorted({ev.venue for ev in parsed})
    instruments = sorted({ev.instrument_id for ev in parsed})
    has_synthetic = any(ev.status == "synthetic" for ev in parsed)

    # 1. Trade flow & CVD (withhold CVD whenever any trade side is unknown)
    trade_events = [ev for ev in parsed if ev.event_type == "trade"]
    buy_vol = 0.0
    sell_vol = 0.0
    unknown_vol = 0.0
    unknown_count = 0
    for ev in trade_events:
        side = ev.payload.side
        qty = float(ev.payload.quantity)
        if side == "buy":
            buy_vol += qty
        elif side == "sell":
            sell_vol += qty
        else:
            unknown_vol += qty
            unknown_count += 1

    if not trade_events:
        cvd_block = {
            "status": "UNAVAILABLE",
            "cvd": None,
            "buy_volume": 0.0,
            "sell_volume": 0.0,
            "unknown_volume": 0.0,
            "unknown_side_trades": 0,
            "reason": "No trade events in stream",
        }
    elif unknown_count > 0:
        cvd_block = {
            "status": "UNAVAILABLE",
            "cvd": None,
            "buy_volume": round(buy_vol, 8),
            "sell_volume": round(sell_vol, 8),
            "unknown_volume": round(unknown_vol, 8),
            "unknown_side_trades": unknown_count,
            "reason": "CVD withheld because trade side classification is incomplete (unknown side present)",
        }
    else:
        cvd_block = {
            "status": "COMPUTED",
            "cvd": round(buy_vol - sell_vol, 8),
            "buy_volume": round(buy_vol, 8),
            "sell_volume": round(sell_vol, 8),
            "unknown_volume": 0.0,
            "unknown_side_trades": 0,
            "reason": None,
        }

    # 2. Order-book reconstruction (delegated to existing order_book_research)
    ob_raw = [
        ev.model_dump(mode="json")
        for ev in parsed
        if ev.event_type in ("order_book_snapshot", "order_book_delta")
    ]
    order_book_block = reconstruct_order_book(ob_raw, depth_bps=depth_bps) if ob_raw else {"status": "UNAVAILABLE", "reason": "No order-book events in stream"}

    # 3. Liquidations, Funding, Open Interest summaries
    liq_events = [ev for ev in parsed if ev.event_type == "liquidation"]
    liq_summary = {
        "count": len(liq_events),
        "buy_notional": round(sum(ev.payload.price * ev.payload.quantity for ev in liq_events if ev.payload.side in ("buy", "long")), 6),
        "sell_notional": round(sum(ev.payload.price * ev.payload.quantity for ev in liq_events if ev.payload.side in ("sell", "short")), 6),
    }

    funding_events = [ev for ev in parsed if ev.event_type == "funding"]
    latest_funding = funding_events[-1] if funding_events else None
    oi_events = [ev for ev in parsed if ev.event_type == "open_interest"]
    latest_oi = oi_events[-1] if oi_events else None

    gate = licensing_gate or DataLicensingGate()
    feed_status, status_reason = _evaluate_feed_status(
        providers,
        has_synthetic=has_synthetic,
        has_gaps=bool(replay["sequence_gaps"]),
        has_stale=bool(replay["stale_event_ids"]),
        attested_sources=attested_sources,
        provider_healthy=provider_healthy,
        licensing_gate=gate,
    )

    event_times = [ev.event_time.astimezone(timezone.utc) for ev in parsed]
    received_times = [ev.received_at.astimezone(timezone.utc) for ev in parsed]

    return {
        "status": feed_status,
        "status_reason": status_reason,
        "provenance": {
            "providers": sorted(providers),
            "venues": venues,
            "instruments": instruments,
            "first_event_time": min(event_times).isoformat().replace("+00:00", "Z") if event_times else None,
            "last_event_time": max(event_times).isoformat().replace("+00:00", "Z") if event_times else None,
            "last_received_at": max(received_times).isoformat().replace("+00:00", "Z") if received_times else None,
        },
        "replay": replay,
        "orderflow": cvd_block,
        "order_book": order_book_block,
        "liquidations": liq_summary,
        "funding": (
            {
                "rate": latest_funding.payload.rate,
                "interval": latest_funding.payload.interval,
                "settlement_currency": latest_funding.payload.settlement_currency,
                "event_time": latest_funding.event_time.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "provider": latest_funding.provider,
                "venue": latest_funding.venue,
            }
            if latest_funding
            else None
        ),
        "open_interest": (
            {
                "open_interest": latest_oi.payload.value,
                "unit": latest_oi.payload.unit,
                "event_time": latest_oi.event_time.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "provider": latest_oi.provider,
                "venue": latest_oi.venue,
            }
            if latest_oi
            else None
        ),
        "research_only": True,
        "broker_execution": False,
        "real_money": False,
    }
