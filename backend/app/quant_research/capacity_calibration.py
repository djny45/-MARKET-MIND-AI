"""Provider-backed capacity and market-impact calibration (research-only).

Uses verified historical observations from ``quant_research.data`` and reuses
``microstructure``, ``stat_arb``, ``statistical_validation`` and ``options``.
Distinguishes observed data, derived estimates, uncalibrated model assumptions
and UNAVAILABLE measurements. Never fabricates volume, spread, depth or impact
observations, and never executes orders or writes to a database.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

import numpy as np

from ..quant_research import data as quant_data
from ..quant_research import microstructure, options, stat_arb, statistical_validation as sv
from ..quant_research.foundation import QuantResearchError, as_1d_array, result_envelope

CALIBRATION_VERSION = "capacity-impact-calibration-1.0.0"
MIN_OBSERVATIONS = 30
MIN_VOLUME_OBSERVATIONS = 30
MIN_BOOK_OBSERVATIONS = 20
PARTICIPATION_LEVELS = (0.001, 0.01, 0.05, 0.10)
# Documented uncalibrated research coefficients (price units per share^2 etc.).
DEFAULT_ETA = 0.0001
DEFAULT_GAMMA = 0.000001
DEFAULT_RISK_AVERSION = 1_000_000.0


class CapacityDataError(QuantResearchError):
    """Raised when verified capacity inputs are missing or invalid."""


def _require_positive_volumes(bars: list[dict[str, Any]]) -> tuple[np.ndarray, dict[str, Any]]:
    values, missing, zero, negative = [], 0, 0, 0
    for row in bars:
        raw = row.get("volume")
        if raw is None or raw == "":
            missing += 1
            continue
        try:
            number = float(raw)
        except (TypeError, ValueError):
            missing += 1
            continue
        if not math.isfinite(number):
            missing += 1
        elif number < 0:
            negative += 1
        elif number == 0:
            zero += 1
        else:
            values.append(number)
    diagnostics = {
        "positive_volume_observations": len(values),
        "missing_volume_observations": missing,
        "zero_volume_observations": zero,
        "negative_volume_observations": negative,
    }
    return np.asarray(values, dtype=float), diagnostics


def _observed_book_metrics(order_book: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Genuine L2 snapshots only; never infer depth or spread from OHLCV."""
    if not isinstance(order_book, list) or len(order_book) < MIN_BOOK_OBSERVATIONS:
        return {
            "available": False,
            "reason": f"requires at least {MIN_BOOK_OBSERVATIONS} verified L2 snapshots; none supplied",
            "spread": None, "depth": None, "imbalance": None,
            "sample_count": len(order_book) if isinstance(order_book, list) else 0,
        }
    spreads, depths, imbalances = [], [], []
    for snapshot in order_book:
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("bids"), list) or not isinstance(snapshot.get("asks"), list):
            continue
        try:
            result = microstructure.order_book_imbalance(snapshot["bids"], snapshot["asks"])
        except (ValueError, QuantResearchError):
            continue
        spreads.append(result["spread"])
        depths.append(result["bid_quantity"] + result["ask_quantity"])
        imbalances.append(result["imbalance"])
    if len(spreads) < MIN_BOOK_OBSERVATIONS:
        return {"available": False, "reason": "insufficient valid L2 snapshots", "sample_count": len(spreads)}
    return {
        "available": True,
        "sample_count": len(spreads),
        "mean_spread": float(np.mean(spreads)),
        "mean_depth": float(np.mean(depths)),
        "mean_imbalance": float(np.mean(imbalances)),
        "classification": "OBSERVED_VERIFIED_L2_SNAPSHOTS",
        "limitations": ["Point-in-time displayed depth; hidden liquidity and queue position are unobservable."],
    }


def calibrate_instrument(
    dataset: dict[str, Any],
    *,
    symbol: str,
    order_book: list[dict[str, Any]] | None = None,
    signed_order_flow: list[float] | None = None,
    eta: float = DEFAULT_ETA,
    gamma: float = DEFAULT_GAMMA,
    risk_aversion: float = DEFAULT_RISK_AVERSION,
    n_boot: int = 500,
    seed: int = 202712,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Capacity diagnostics for one verified historical instrument."""
    bars = dataset.get("bars") if isinstance(dataset, dict) else None
    if not isinstance(bars, list) or len(bars) < MIN_OBSERVATIONS:
        return {
            "instrument": symbol, "status": "UNAVAILABLE",
            "reason": f"insufficient verified observations ({len(bars) if isinstance(bars, list) else 0} < {MIN_OBSERVATIONS})",
            "unavailable_measurements": ["all_capacity_metrics"],
            "tests": [],
        }
    returns = as_1d_array(dataset.get("returns"), "returns", min_length=MIN_OBSERVATIONS - 1)
    closes = as_1d_array(dataset.get("closes"), "closes", min_length=MIN_OBSERVATIONS)
    volumes, volume_diag = _require_positive_volumes(bars)
    prov = dataset.get("provenance") or {}
    period = dataset.get("observation_period") or {}
    currency = prov.get("currency")
    units = prov.get("units")
    source = prov.get("provider_source") or (prov.get("source") or "unattributed")
    status = prov.get("status") or dataset.get("data_classification") or "UNKNOWN"
    observations = len(bars)
    daily_vol = float(np.std(returns, ddof=1))
    annualized_vol = float(np.sqrt(252) * daily_vol)
    vol_boot = sv.bootstrap_confidence_interval(returns, n_boot=n_boot, alpha=alpha, seed=seed)
    rolling_vol_20 = float(np.std(returns[-20:], ddof=1))

    unavailable: list[dict[str, str]] = []
    warnings: list[str] = []
    diag = dataset.get("diagnostics") or {}
    if diag.get("missing_candles"):
        warnings.append(f"{diag['missing_candles']} missing intervals detected; not interpolated")
    if volume_diag["zero_volume_observations"] or volume_diag["missing_volume_observations"]:
        warnings.append("zero or missing volume rows excluded from volume averages")
    if "ECB" in str(source).upper() or volume_diag["positive_volume_observations"] < MIN_VOLUME_OBSERVATIONS:
        unavailable.append({
            "measurement": "traded_volume_and_turnover",
            "reason": "verified positive traded volume unavailable (reference fixings or insufficient positive-volume rows)",
        })

    volume_metrics = None
    if volumes.size >= MIN_VOLUME_OBSERVATIONS:
        adv = float(np.mean(volumes))
        vol_std = float(np.std(volumes, ddof=1))
        vol_cv = vol_std / adv if adv > 0 else None
        vol_bootstrap = sv.bootstrap_confidence_interval(volumes, n_boot=n_boot, alpha=alpha, seed=seed)
        volume_autocorr = sv.ljung_box(np.log(volumes), lags=min(8, max(1, volumes.size // 5)))
        volume_metrics = {
            "classification": "OBSERVED_VERIFIED_VOLUME",
            "average_daily_volume": adv,
            "rolling_20_average_volume": float(np.mean(volumes[-20:])),
            "volume_std": vol_std,
            "volume_coefficient_of_variation": vol_cv,
            "bootstrap_ci_95": {"lower": vol_bootstrap["lower"], "upper": vol_bootstrap["upper"]},
            "volume_autocorrelation": {"statistic": volume_autocorr["statistic"], "p_value": volume_autocorr["p_value"]},
            "quality": volume_diag,
        }

    turnover_metrics = None
    if volume_metrics and currency and units and ("per share" in units.lower() or "per unit" in units.lower()):
        turnovers = closes[-volumes.size:] * volumes
        turnover_metrics = {
            "classification": "DERIVED_FROM_VERIFIED_PRICE_AND_VOLUME",
            "currency": currency, "price_unit": units,
            "average_daily_turnover": float(np.mean(turnovers)),
            "rolling_20_turnover": float(np.mean(turnovers[-20:])),
            "turnover_std": float(np.std(turnovers, ddof=1)),
        }
    elif volume_metrics:
        unavailable.append({
            "measurement": "turnover",
            "reason": "currency or price unit is not declared by the provider; refusing to invent unit conversion",
        })

    book = _observed_book_metrics(order_book)
    if not book["available"]:
        unavailable.append({"measurement": "spread_and_order_book_depth", "reason": book["reason"]})

    kyle = None
    if isinstance(signed_order_flow, (list, tuple)) and len(signed_order_flow) >= MIN_OBSERVATIONS:
        try:
            kyle = microstructure.kyle_lambda(returns[:len(signed_order_flow)], signed_order_flow)
            if kyle["r_squared"] < 0.1:
                warnings.append("Kyle's lambda R² is low; impact estimate is weak")
        except (ValueError, QuantResearchError) as exc:
            unavailable.append({"measurement": "kyle_lambda", "reason": str(exc)})
    else:
        unavailable.append({"measurement": "kyle_lambda", "reason": "verified signed order flow unavailable"})

    impact = None
    if volume_metrics:
        adv = volume_metrics["average_daily_volume"]
        sqrt_impact = [
            {
                "participation_rate": p,
                "order_shares": adv * p,
                **microstructure.square_root_impact(
                    order_shares=adv * p, average_daily_volume=adv,
                    daily_volatility=daily_vol, price=float(closes[-1]),
                ),
            }
            for p in PARTICIPATION_LEVELS
        ]
        ac = microstructure.almgren_chriss(
            shares=adv * 0.05, daily_volume=adv, volatility=daily_vol,
            eta=eta, gamma=gamma, risk_aversion=risk_aversion, horizon_days=1.0, slices=10,
        )
        impact = {
            "classification": "DERIVED_MODEL_ESTIMATE_NOT_EXECUTABLE_LIMIT",
            "volatility_source": "OBSERVED_HISTORICAL_RETURNS",
            "square_root_impact": sqrt_impact,
            "almgren_chriss": {
                "temporary_impact_cost": ac["temporary_impact_cost"],
                "permanent_impact_cost": ac["permanent_impact_cost"],
                "timing_risk_penalty": ac["timing_risk_penalty"],
                "total_estimated_cost": ac["total_estimated_cost"],
                "assumed_eta": eta, "assumed_gamma": gamma,
                "assumed_risk_aversion": risk_aversion,
                "calibration_status": "UNVALIDATED_UNCALIBRATED_COEFFICIENTS",
            },
        }
    else:
        unavailable.append({
            "measurement": "square_root_and_almgren_chriss_impact",
            "reason": "requires verified positive traded volume and historical volatility",
        })

    # Out-of-sample volatility scaling check (no lookahead in parameters).
    split = int(len(returns) * 0.7)
    in_sample, holdout = returns[:split], returns[split:]
    oos = None
    if len(in_sample) >= 20 and len(holdout) >= 10:
        insample_vol = float(np.std(in_sample, ddof=1))
        holdout_vol = float(np.std(holdout, ddof=1))
        arch = sv.arch_lm_test(in_sample, lags=min(5, max(1, len(in_sample) // 10)))
        oos = {
            "chronological_split": "in_sample_volatility_only_holdout_evaluation",
            "lookahead_guard": True,
            "in_sample_daily_volatility": insample_vol,
            "holdout_daily_volatility": holdout_vol,
            "volatility_ratio": holdout_vol / insample_vol if insample_vol > 0 else None,
            "in_sample_arch_lm": {"statistic": arch["statistic"], "p_value": arch["p_value"]},
            "sample_adequate": len(in_sample) >= 30 and len(holdout) >= 20,
        }

    tests = []
    if volume_metrics:
        tests.append({"instrument": symbol, "test": "volume_autocorrelation", "p_value": volume_metrics["volume_autocorrelation"]["p_value"]})
    if oos and oos["sample_adequate"]:
        tests.append({"instrument": symbol, "test": "in_sample_arch_lm", "p_value": oos["in_sample_arch_lm"]["p_value"]})

    model_confidence = "low"
    if volume_metrics and oos and oos["sample_adequate"] and book["available"] and kyle:
        model_confidence = "moderate"
    elif volume_metrics and oos and oos["sample_adequate"]:
        model_confidence = "low_to_moderate"

    return {
        "instrument": symbol,
        "status": "CALIBRATED_RESEARCH_ESTIMATE",
        "provider": source,
        "data_status": status,
        "observation_count": observations,
        "historical_period": {"start": period.get("start"), "end": period.get("end")},
        "retrieval_timestamp": dataset.get("retrieval_timestamp"),
        "currency": currency, "units": units,
        "data_quality_warnings": warnings,
        "unavailable_measurements": unavailable,
        "observed": {
            "classification": "OBSERVED_VERIFIED_HISTORICAL",
            "last_close": float(closes[-1]),
            "historical_daily_volatility": daily_vol,
            "annualized_realized_volatility": annualized_vol,
            "rolling_20_daily_volatility": rolling_vol_20,
            "volatility_bootstrap_ci_95": {"lower": vol_boot["lower"], "upper": vol_boot["upper"]},
            "volume": volume_metrics,
            "turnover": turnover_metrics,
            "order_book": book,
            "kyle_lambda": kyle,
        },
        "derived_estimates": {"impact": impact},
        "out_of_sample_validation": oos,
        "model_confidence": model_confidence,
        "validation_status": "VOLATILITY_OOS_CHECK_ONLY_IMPACT_UNVALIDATED"
            if impact else "INSUFFICIENT_VERIFIED_VOLUME",
        "tests": tests,
        "limitations": [
            "Research estimates only; not executable capacity or trading limits.",
            "Almgren-Chriss eta/gamma and risk aversion are documented assumptions, not empirically calibrated from fills.",
            "Square-root impact scaling requires venue-specific calibration before any operational interpretation.",
        ],
    }


def calibrate_capacity_universe(
    instruments: list[dict[str, Any]],
    *,
    order_book_by_symbol: dict[str, list[dict[str, Any]]] | None = None,
    signed_flow_by_symbol: dict[str, list[float]] | None = None,
    eta: float = DEFAULT_ETA,
    gamma: float = DEFAULT_GAMMA,
    risk_aversion: float = DEFAULT_RISK_AVERSION,
    n_boot: int = 500,
    seed: int = 202712,
    fdr_alpha: float = 0.05,
    allow_provider_fetch: bool = False,
) -> dict[str, Any]:
    """Cross-instrument capacity calibration with FDR and provenance."""
    if not isinstance(instruments, list) or not 1 <= len(instruments) <= 25:
        raise CapacityDataError("instruments must contain between 1 and 25 specs")
    if not isinstance(fdr_alpha, (int, float)) or not 0.001 <= fdr_alpha <= 0.2:
        raise CapacityDataError("fdr_alpha must be between 0.001 and 0.2")
    books = order_book_by_symbol or {}
    flows = signed_flow_by_symbol or {}
    rows, tests = [], []
    for spec in instruments:
        symbol = str(spec.get("symbol") or "").strip().upper()
        if not symbol or len(symbol) > 32:
            rows.append({"instrument": symbol or "UNKNOWN", "status": "UNAVAILABLE",
                         "reason": "invalid symbol", "tests": []})
            continue
        try:
            dataset = quant_data.load_verified_history(
                symbol=symbol,
                interval=str(spec.get("interval") or "1d"),
                limit=int(spec.get("limit") or 500),
                min_observations=MIN_OBSERVATIONS,
                market_group=spec.get("market_group"),
                allow_provider_fetch=allow_provider_fetch or bool(spec.get("allow_provider_fetch")),
            )
            row = calibrate_instrument(
                dataset, symbol=symbol, order_book=books.get(symbol),
                signed_order_flow=flows.get(symbol), eta=eta, gamma=gamma,
                risk_aversion=risk_aversion, n_boot=n_boot, seed=seed, alpha=fdr_alpha,
            )
        except QuantResearchError as exc:
            row = {
                "instrument": symbol, "status": "UNAVAILABLE", "reason": str(exc),
                "provider": None, "observation_count": 0,
                "unavailable_measurements": ["all_capacity_metrics"], "tests": [],
            }
        rows.append(row)
        tests.extend(row.get("tests", []))

    fdr = stat_arb.benjamini_hochberg_fdr([t["p_value"] for t in tests], alpha=fdr_alpha) if tests else {
        "q_values": [], "discoveries": 0, "alpha": fdr_alpha, "method": "benjamini_hochberg",
    }
    for index, test in enumerate(tests):
        test["q_value"] = fdr["q_values"][index]
        test["significant_after_fdr"] = test["q_value"] <= fdr_alpha
        for row in rows:
            if row["instrument"] == test["instrument"]:
                row.setdefault("fdr_tests", []).append(test)
    calibrated = [r for r in rows if r["status"] == "CALIBRATED_RESEARCH_ESTIMATE"]
    return result_envelope("capacity_impact_calibration", {
        "calibration_version": CALIBRATION_VERSION,
        "instrument": (rows[0]["instrument"] if len(rows) == 1 else "multi_instrument_universe"),
        "instruments_requested": len(instruments),
        "instruments_calibrated": len(calibrated),
        "instruments_unavailable": len(rows) - len(calibrated),
        "instruments": rows,
        "multiple_testing_control": fdr,
        "cross_instrument_comparison": [
            {
                "instrument": r["instrument"],
                "provider": r["provider"],
                "annualized_volatility": r["observed"]["annualized_realized_volatility"],
                "average_daily_volume": (r["observed"].get("volume") or {}).get("average_daily_volume"),
                "average_daily_turnover": (r["observed"].get("turnover") or {}).get("average_daily_turnover"),
                "model_confidence": r["model_confidence"],
                "validation_status": r["validation_status"],
            }
            for r in calibrated
        ],
        "data_classification": "HISTORICAL_VERIFIED_PROVIDER_RESEARCH_ESTIMATE",
        "boundary": "research_only_no_broker_no_order_execution_no_executable_capacity_limits",
        "assumptions": [
            "Volume and turnover require verified positive traded volume from the provider; ECB fixings and zero-volume rows are excluded.",
            "Order-book spread and depth require genuine L2 snapshots; OHLCV-derived volume profiles are never treated as trade-level depth.",
            "Impact coefficients are documented assumptions; without verified execution prints impact remains unvalidated.",
        ],
        "limitations": [
            "Small historical holdouts and approximate FDR p-values are not proof of future impact or capacity.",
            "Missing providers return UNAVAILABLE and are never substituted with another instrument.",
        ],
    }, inputs={"instruments": [r["instrument"] for r in rows],
               "eta": eta, "gamma": gamma, "risk_aversion": risk_aversion,
               "n_boot": n_boot, "fdr_alpha": fdr_alpha})
