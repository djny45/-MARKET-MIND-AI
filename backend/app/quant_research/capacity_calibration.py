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
from ..quant_research import microstructure, options, statistical_validation as sv
from ..quant_research.foundation import QuantResearchError, as_1d_array, result_envelope

CALIBRATION_VERSION = "capacity-impact-calibration-1.0.0"
MIN_OBSERVATIONS = quant_data.MIN_UNIVERSE_OBSERVATIONS
MIN_VOLUME_OBSERVATIONS = 30
MIN_BOOK_OBSERVATIONS = 20
MIN_IMPACT_OBSERVATIONS = 30
MIN_OOS_IMPACT_OBSERVATIONS = 10
CALIBRATION_STATUSES = (
    "VALIDATED", "PARTIALLY_VALIDATED", "UNVALIDATED",
    "UNVALIDATED_UNCALIBRATED_COEFFICIENTS", "INSUFFICIENT_DATA", "UNAVAILABLE", "FAILED",
)
METRIC_CLASSIFICATIONS = ("OBSERVED", "DERIVED", "MODEL_ESTIMATE", "ASSUMPTION", "UNAVAILABLE")
CAPACITY_DISCLAIMER = "Research estimates only — not executable trading limits."
PARTICIPATION_LEVELS = (0.001, 0.01, 0.05, 0.10)
# Documented uncalibrated research coefficients (price units per share^2 etc.).
DEFAULT_ETA = 0.0001
DEFAULT_GAMMA = 0.000001
DEFAULT_RISK_AVERSION = 1_000_000.0
MAX_UNIVERSE_INSTRUMENTS = quant_data.MAX_UNIVERSE_INSTRUMENTS
MAX_HISTORY_LIMIT = quant_data.MAX_HISTORY_LIMIT
SYMBOL_PATTERN = quant_data.SYMBOL_PATTERN
MAX_ORDER_BOOK_SNAPSHOTS = 1000
MAX_ORDER_BOOK_LEVELS = 100
MAX_SERIES_OBSERVATIONS = 10_000


class CapacityDataError(QuantResearchError):
    """Raised when verified capacity inputs are missing or invalid."""


def validate_universe_parameters(
    *,
    eta: float,
    gamma: float,
    risk_aversion: float,
    n_boot: int,
    seed: int,
    fdr_alpha: float,
) -> None:
    """Validate bounded, finite calibration parameters before any computation."""
    for name, value in (("eta", eta), ("gamma", gamma), ("risk_aversion", risk_aversion)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 < value <= 1e12:
            raise CapacityDataError(f"{name} must be a finite positive number <= 1e12")
    if isinstance(n_boot, bool) or not isinstance(n_boot, int) or not 50 <= n_boot <= 5000:
        raise CapacityDataError("n_boot must be an integer between 50 and 5000")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise CapacityDataError("seed must be an integer between 0 and 2**32-1")
    if isinstance(fdr_alpha, bool) or not isinstance(fdr_alpha, (int, float)) or not math.isfinite(fdr_alpha) or not 0.001 <= fdr_alpha <= 0.2:
        raise CapacityDataError("fdr_alpha must be between 0.001 and 0.2")


def discover_capacity_universe(
    market_groups: list[str] | None = None,
    *,
    max_symbols: int = MAX_UNIVERSE_INSTRUMENTS,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Resolve the instrument universe from the shared catalog discovery."""
    return quant_data.discover_instrument_universe(market_groups, max_symbols=max_symbols, limit=300)


def _normalize_universe_spec(spec: Any) -> tuple[dict[str, Any], str | None]:
    """Validate one instrument spec using the shared universe rules."""
    return quant_data.normalize_instrument_spec(spec, default_limit=300)


def _apply_fdr_family(tests: list[dict[str, Any]], *, alpha: float) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Shared FDR eligibility filter and Benjamini-Hochberg correction."""
    fdr, eligible, excluded = sv.apply_fdr_family(tests, alpha=alpha, symbol_key="instrument")
    fdr["exactness"] = "approximate_asymptotic_and_monte_carlo_permutation"
    return fdr, eligible, excluded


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
        except (ValueError, TypeError, QuantResearchError):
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
        "classification": "OBSERVED",
        "limitations": ["Point-in-time displayed depth; hidden liquidity and queue position are unobservable."],
    }


def calibrate_square_root_coefficient(
    observations: list[dict[str, Any]] | None,
    *,
    n_boot: int = 500,
    seed: int = 202712,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Estimate and out-of-sample check the square-root coefficient k.

    Requires genuine verified execution/impact observations with participation,
    daily volatility and realized impact in basis points. OHLCV bars are never
    used to infer execution slippage.
    """
    if not isinstance(observations, list) or not observations:
        return {
            "status": "UNVALIDATED_UNCALIBRATED_COEFFICIENTS",
            "coefficient": 1.0,
            "coefficient_classification": "ASSUMPTION",
            "reason": "no verified execution/impact observations; coefficient remains the uncalibrated unit assumption",
        }
    participation, daily_vol, realized_bps = [], [], []
    for row in observations:
        if not isinstance(row, dict):
            continue
        raw = (row.get("participation_rate"), row.get("daily_volatility"), row.get("realized_impact_bps"))
        # Reject bools/strings: True would otherwise parse as participation 1.0.
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in raw):
            continue
        try:
            p, v, bps = float(raw[0]), float(raw[1]), float(raw[2])
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(p) and math.isfinite(v) and math.isfinite(bps)) or not (0 < p <= 1) or v <= 0 or bps < 0:
            continue
        participation.append(p)
        daily_vol.append(v)
        realized_bps.append(bps)
    n = len(participation)
    if n < MIN_IMPACT_OBSERVATIONS:
        return {
            "status": "INSUFFICIENT_DATA",
            "coefficient": 1.0,
            "coefficient_classification": "ASSUMPTION",
            "observations": n,
            "minimum_required": MIN_IMPACT_OBSERVATIONS,
            "reason": "insufficient verified execution/impact observations for coefficient estimation",
        }
    p_arr, v_arr, b_arr = (np.asarray(a, dtype=float) for a in (participation, daily_vol, realized_bps))
    normalizer = v_arr * np.sqrt(p_arr) * 10_000.0
    k_obs = b_arr / normalizer
    coefficient = float(np.median(k_obs))
    denom = float(np.dot(normalizer, normalizer))
    lsq_coefficient = float(np.dot(normalizer, b_arr) / denom) if denom > 0 else None
    estimator_ratio = (
        lsq_coefficient / coefficient
        if lsq_coefficient is not None and coefficient not in (0.0,) and math.isfinite(lsq_coefficient)
        else None
    )
    estimator_stable = estimator_ratio is not None and 2.0 / 3.0 <= estimator_ratio <= 1.5
    rng = np.random.default_rng(seed)
    boot_idx = rng.integers(0, n, size=(n_boot, n))
    boot = np.median(k_obs[boot_idx], axis=1)
    ci = {"lower": float(np.percentile(boot, 100 * alpha / 2)), "upper": float(np.percentile(boot, 100 * (1 - alpha / 2))), "method": "percentile_bootstrap", "estimator": "median"}
    boot_lsq = (normalizer[boot_idx] * b_arr[boot_idx]).sum(axis=1) / np.maximum((normalizer[boot_idx] ** 2).sum(axis=1), 1e-300)
    ci_lsq = {"lower": float(np.percentile(boot_lsq, 100 * alpha / 2)), "upper": float(np.percentile(boot_lsq, 100 * (1 - alpha / 2))), "method": "percentile_bootstrap", "estimator": "least_squares_through_origin"}
    split = int(n * 0.7)
    train_k = float(np.median(k_obs[:split]))
    train_lsq = float(np.dot(normalizer[:split], b_arr[:split]) / np.dot(normalizer[:split], normalizer[:split])) if split else coefficient
    oos_predicted = train_k * normalizer[split:]
    oos_residual = b_arr[split:] - oos_predicted
    oos_lsq_residual = b_arr[split:] - train_lsq * normalizer[split:]
    oos_n = oos_residual.size
    rmse = float(np.sqrt(np.mean(oos_residual ** 2))) if oos_n else None
    mae = float(np.mean(np.abs(oos_residual))) if oos_n else None
    mape = float(np.mean(np.abs(oos_residual) / np.maximum(b_arr[split:], 1e-9))) if oos_n else None
    rmse_lsq = float(np.sqrt(np.mean(oos_lsq_residual ** 2))) if oos_n else None
    rolling = [
        {"window_end": end, "rolling_coefficient": float(np.median(k_obs[max(0, end - 20):end]))}
        for end in range(20, n + 1, 5)
    ]
    residuals = b_arr - coefficient * normalizer
    lb = sv.ljung_box(residuals, lags=min(8, max(1, n // 5)))
    if oos_n < MIN_OOS_IMPACT_OBSERVATIONS:
        status = "INSUFFICIENT_DATA"
    elif mape is not None and mape <= 0.25 and lb["p_value"] >= 0.05 and estimator_stable:
        status = "VALIDATED"
    else:
        status = "PARTIALLY_VALIDATED"
    return {
        "status": status,
        "coefficient": coefficient,
        "coefficient_classification": "ESTIMATED_COEFFICIENT",
        "estimator_comparison": {
            "primary_estimator": "median",
            "median_coefficient": coefficient,
            "least_squares_through_origin_coefficient": lsq_coefficient,
            "least_squares_bootstrap_ci_95": ci_lsq,
            "ratio_least_squares_to_median": estimator_ratio,
            "stable_within_factor_1_5": estimator_stable,
            "methodology": "median is robust to outlier prints; least-squares through origin is the efficient estimator under homoskedastic normalizer-scaled errors. Large divergence signals estimator instability, not a validated coefficient.",
        },
        "observations": n,
        "estimation_observations": split,
        "evaluation_observations": oos_n,
        "bootstrap_ci_95": ci,
        "rolling_coefficient_stability": rolling,
        "out_of_sample": {"rmse_bps": rmse, "mae_bps": mae, "mape": mape, "rmse_bps_least_squares": rmse_lsq, "lookahead_guard": True,
                          "chronological_split": "train_median_coefficient_only_holdout_evaluation"},
        "residual_diagnostics": {"ljung_box_statistic": lb["statistic"], "ljung_box_p_value": lb["p_value"]},
        "seed": seed,
        "limitations": ["Coefficient estimated only from caller-supplied verified execution prints; never inferred from OHLCV."],
    }


def _almgren_chriss_sensitivity(*, shares: float, adv: float, volatility: float,
                                eta: float, gamma: float, risk_aversion: float) -> dict[str, Any]:
    rows = []
    for label, mult_eta, mult_risk, horizon in (
        ("baseline", 1.0, 1.0, 1.0), ("low_eta", 0.5, 1.0, 1.0), ("high_eta", 2.0, 1.0, 1.0),
        ("low_risk_aversion", 1.0, 0.5, 1.0), ("high_risk_aversion", 1.0, 2.0, 1.0),
        ("short_horizon", 1.0, 1.0, 0.25), ("long_horizon", 1.0, 1.0, 5.0),
    ):
        out = microstructure.almgren_chriss(
            shares=shares, daily_volume=adv, volatility=volatility,
            eta=eta * mult_eta, gamma=gamma, risk_aversion=risk_aversion * mult_risk,
            horizon_days=horizon, slices=10,
        )
        rows.append({
            "scenario": label, "eta_multiplier": mult_eta, "risk_aversion_multiplier": mult_risk,
            "horizon_days": horizon,
            "temporary_impact_cost": out["temporary_impact_cost"],
            "permanent_impact_cost": out["permanent_impact_cost"],
            "timing_risk_penalty": out["timing_risk_penalty"],
            "total_estimated_cost": out["total_estimated_cost"],
            "classification": "MODEL_ESTIMATE",
        })
    totals = [r["total_estimated_cost"] for r in rows]
    return {"scenarios": rows, "min_total_cost": min(totals), "max_total_cost": max(totals),
            "stability_ratio": max(totals) / max(min(totals), 1e-12)}


def _permutation_autocorr_p(values: np.ndarray, *, n_perm: int = 999, seed: int = 202712) -> dict[str, Any]:
    """Monte Carlo permutation p-value for lag-1 autocorrelation of log volume."""
    n = values.size
    if n < 30:
        return {"p_value": None, "method": "INSUFFICIENT_DATA", "observations": n}
    centered = values - np.mean(values)
    denom = float(np.dot(centered, centered))
    if denom <= 0:
        return {"p_value": None, "method": "DEGENERATE_SERIES", "observations": n}
    observed = abs(float(np.dot(centered[:-1], centered[1:]) / denom))
    rng = np.random.default_rng(seed)
    count = 0
    for _ in range(n_perm):
        shuffled = rng.permutation(values)
        c = shuffled - np.mean(shuffled)
        d = float(np.dot(c, c))
        if d <= 0:
            continue
        if abs(float(np.dot(c[:-1], c[1:]) / d)) >= observed - 1e-12:
            count += 1
    return {
        "lag1_autocorrelation": observed,
        "p_value": float((count + 1) / (n_perm + 1)),
        "method": f"monte_carlo_permutation_b_{n_perm}_seed_{seed}",
        "approximation": "APPROXIMATE_MONTE_CARLO_P_VALUE",
        "observations": n,
    }


def walk_forward_volatility_validation(
    returns: np.ndarray,
    *,
    min_train: int = 30,
    step: int = 5,
    n_boot: int = 500,
    seed: int = 202712,
) -> dict[str, Any]:
    """Expanding-window realized-volatility walk-forward with no future leakage.

    Each forecast uses only returns strictly before the evaluation window.
    """
    n = returns.size
    if n < min_train + step:
        return {
            "status": "INSUFFICIENT_DATA", "windows": 0, "lookahead_guard": True,
            "minimum_required": min_train + step, "observations": n,
        }
    predicted, realized = [], []
    windows = []
    for end in range(min_train + step, n + 1, step):
        train = returns[:end - step]
        holdout = returns[end - step:end]
        if holdout.size < step or train.size < min_train:
            continue
        p = float(np.std(train, ddof=1))
        r = float(np.std(holdout, ddof=1))
        if p <= 0:
            continue
        predicted.append(p)
        realized.append(r)
        windows.append({"train_end_exclusive": end - step, "evaluation_end_exclusive": end,
                        "predicted_daily_volatility": p, "realized_daily_volatility": r})
    if len(windows) < 3:
        return {"status": "INSUFFICIENT_DATA", "windows": len(windows), "lookahead_guard": True,
                "reason": "fewer than 3 non-overlapping walk-forward windows", "minimum_required": 3}
    p_arr, r_arr = np.asarray(predicted), np.asarray(realized)
    errors = r_arr - p_arr
    ratios = r_arr / p_arr
    ratio_boot = (
        sv.bootstrap_confidence_interval(ratios, n_boot=n_boot, alpha=0.05, seed=seed)
        if ratios.size >= 5 else {
            "lower": None, "upper": None, "method": "UNAVAILABLE_INSUFFICIENT_WINDOWS",
            "observations": int(ratios.size),
            "reason": "bootstrap CI requires at least 5 walk-forward windows",
        }
    )
    resid = (
        sv.residual_diagnostics(errors, lags=min(5, max(1, len(errors) // 3)),
                                arch_lags=min(3, max(1, len(errors) // 5)),
                                n_boot=n_boot, seed=seed)
        if errors.size >= 30 else {
            "status": "INSUFFICIENT_DATA",
            "reason": f"residual diagnostics require >=30 walk-forward windows; {errors.size} available",
        }
    )
    rmse = float(np.sqrt(np.mean(errors ** 2)))
    mae = float(np.mean(np.abs(errors)))
    status = "PARTIALLY_VALIDATED" if len(windows) >= 6 else "INSUFFICIENT_DATA"
    return {
        "status": status,
        "windows": len(windows),
        "lookahead_guard": True,
        "chronological_split": "expanding_train_only_prior_to_each_evaluation_window",
        "minimum_train": min_train,
        "evaluation_window": step,
        "rmse_daily_volatility": rmse,
        "mae_daily_volatility": mae,
        "mean_realized_to_predicted_ratio": float(np.mean(r_arr / p_arr)),
        "ratio_bootstrap_ci_95": {"lower": ratio_boot["lower"], "upper": ratio_boot["upper"],
                                  "method": "percentile_bootstrap"},
        "residual_diagnostics": resid,
        "details": windows,
        "limitations": ["Volatility scaling diagnostic only; does not validate execution impact coefficients."],
    }


MIN_TRADE_PRINTS = 31
MAX_TRADE_FLOW_LIMIT = 1000


def trade_level_kyle_from_prints(trades: Any, provenance: dict[str, Any] | None = None) -> dict[str, Any]:
    """Kyle's lambda from genuine trade prints (price changes vs taker-signed qty)."""
    prints = list(trades or [])
    if len(prints) < MIN_TRADE_PRINTS:
        return {
            "status": "UNAVAILABLE", "validation_status": "UNAVAILABLE",
            "evidence_class": "UNAVAILABLE",
            "reason": f"insufficient trade prints ({len(prints)} < {MIN_TRADE_PRINTS})",
            "observations": len(prints),
            "horizon": "trade_level",
            "provenance": provenance or {},
        }
    prices = np.asarray([float(t.price) for t in prints], dtype=float)
    signed = np.asarray([float(t.signed_quantity) for t in prints], dtype=float)
    if not (np.all(np.isfinite(prices)) and np.all(np.isfinite(signed))) or np.any(prices <= 0):
        return {
            "status": "UNAVAILABLE", "validation_status": "UNAVAILABLE",
            "evidence_class": "UNAVAILABLE",
            "reason": "trade prints contain non-finite or non-positive prices",
            "observations": len(prints),
            "horizon": "trade_level",
            "provenance": provenance or {},
        }
    try:
        result = microstructure.kyle_lambda(np.diff(prices), signed[1:])
    except (ValueError, TypeError, QuantResearchError) as exc:
        return {
            "status": "UNAVAILABLE", "validation_status": "UNAVAILABLE",
            "evidence_class": "UNAVAILABLE",
            "reason": str(exc),
            "observations": len(prints) - 1,
            "horizon": "trade_level",
            "provenance": provenance or {},
        }
    r2 = float(result.get("r_squared") or 0.0)
    return {
        "status": "CALCULATED",
        "evidence_class": "DERIVED",
        "validation_status": "PARTIALLY_VALIDATED" if r2 >= 0.1 else "UNVALIDATED",
        "lambda": result.get("lambda"),
        "intercept": result.get("intercept"),
        "r_squared": r2,
        "t_stat": result.get("t_stat"),
        "observations": len(prints) - 1,
        "horizon": "trade_level_recent_aggtrades",
        "sign_convention": "buyer-initiated (isBuyerMaker=false) positive; seller-initiated (isBuyerMaker=true) negative",
        "provenance": provenance or {},
        "limitations": [
            "Trade-level lambda over recent prints only; not a daily-horizon Kyle lambda.",
            "Linear single-period impact estimate; R-squared indicates strength of evidence.",
        ],
    }


MAX_TRADE_FLOW_LIMIT = 1000
MAX_TRADE_WINDOW_PAGES = 10
MIN_TRADE_BUCKETS = 31


def aggregate_trade_buckets(trades: Any, *, bucket_seconds: int) -> list[dict[str, Any]]:
    """Aggregate prints into complete time buckets (first/last partials dropped).

    Each bucket reports taker-signed volume, total volume, trade count and
    VWAP. Only interior buckets are returned: the first bucket starts
    mid-interval at the window edge and the last may be incomplete.
    """
    if isinstance(bucket_seconds, bool) or not isinstance(bucket_seconds, int) or not 5 <= bucket_seconds <= 3600:
        raise CapacityDataError("bucket_seconds must be an integer between 5 and 3600")
    prints = sorted(trades or [], key=lambda t: t.timestamp)
    if not prints:
        return []
    grouped: dict[int, list[Any]] = {}
    for trade in prints:
        bucket = int(trade.timestamp.timestamp()) // bucket_seconds
        grouped.setdefault(bucket, []).append(trade)
    keys = sorted(grouped)
    buckets = []
    for key in keys[1:-1]:
        rows = grouped[key]
        total_qty = float(sum(t.quantity for t in rows))
        if total_qty <= 0:
            continue
        vwap = float(sum(t.price * t.quantity for t in rows) / total_qty)
        buckets.append({
            "bucket_start": datetime.fromtimestamp(key * bucket_seconds, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
            "bucket_seconds": bucket_seconds,
            "signed_volume": float(sum(t.signed_quantity for t in rows)),
            "total_volume": total_qty,
            "trade_count": len(rows),
            "vwap": vwap,
        })
    return buckets


def bucketed_kyle_from_buckets(buckets: list[dict[str, Any]], provenance: dict[str, Any] | None = None) -> dict[str, Any]:
    """Kyle's lambda from bucket VWAP changes vs bucket signed volume."""
    horizons = f"{buckets[0]['bucket_seconds']}s_buckets" if buckets else "bucketed"
    if len(buckets) < MIN_TRADE_BUCKETS:
        return {
            "status": "UNAVAILABLE", "validation_status": "UNAVAILABLE",
            "evidence_class": "UNAVAILABLE",
            "reason": f"insufficient complete buckets ({len(buckets)} < {MIN_TRADE_BUCKETS})",
            "observations": max(0, len(buckets) - 1),
            "bucket_count": len(buckets),
            "horizon": horizons,
            "provenance": provenance or {},
        }
    prices = np.asarray([float(b["vwap"]) for b in buckets], dtype=float)
    signed = np.asarray([float(b["signed_volume"]) for b in buckets], dtype=float)
    try:
        result = microstructure.kyle_lambda(np.diff(prices), signed[1:])
    except (ValueError, TypeError, QuantResearchError) as exc:
        return {
            "status": "UNAVAILABLE", "validation_status": "UNAVAILABLE",
            "evidence_class": "UNAVAILABLE",
            "reason": str(exc),
            "observations": len(buckets) - 1,
            "bucket_count": len(buckets),
            "horizon": horizons,
            "provenance": provenance or {},
        }
    r2 = float(result.get("r_squared") or 0.0)
    return {
        "status": "CALCULATED",
        "evidence_class": "DERIVED",
        "validation_status": "PARTIALLY_VALIDATED" if r2 >= 0.1 else "UNVALIDATED",
        "lambda": result.get("lambda"),
        "intercept": result.get("intercept"),
        "r_squared": r2,
        "t_stat": result.get("t_stat"),
        "observations": len(buckets) - 1,
        "bucket_count": len(buckets),
        "bucket_seconds": buckets[0]["bucket_seconds"],
        "horizon": horizons,
        "sign_convention": "buyer-initiated (isBuyerMaker=false) positive; seller-initiated (isBuyerMaker=true) negative",
        "provenance": provenance or {},
        "limitations": [
            "Bucket-horizon lambda over the fetched aggTrades window only; not a daily-horizon Kyle lambda.",
            "First/last partial buckets excluded; VWAP price changes include bid-ask bounce residual.",
        ],
    }


def fetch_trade_level_kyle(
    symbol: str, *, limit: int = 1000,
    bucket_seconds: int | None = None, pages: int = 1,
) -> dict[str, Any]:
    """Fetch Binance aggTrades read-only and compute Kyle's lambda.

    Modes: trade-level (default, last ~`limit` prints) or bucketed
    (paginated window of up to `pages`×1000 prints aggregated into
    `bucket_seconds` buckets). Explicit opt-in only. Provider failures return
    UNAVAILABLE with a reason; nothing is fabricated or substituted.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or not 100 <= limit <= MAX_TRADE_FLOW_LIMIT:
        raise CapacityDataError(f"trade_flow_limit must be between 100 and {MAX_TRADE_FLOW_LIMIT}")
    if isinstance(pages, bool) or not isinstance(pages, int) or not 1 <= pages <= MAX_TRADE_WINDOW_PAGES:
        raise CapacityDataError(f"trade_window_pages must be between 1 and {MAX_TRADE_WINDOW_PAGES}")
    if bucket_seconds is not None and (
        isinstance(bucket_seconds, bool) or not isinstance(bucket_seconds, int) or not 5 <= bucket_seconds <= 3600
    ):
        raise CapacityDataError("trade_bucket_seconds must be an integer between 5 and 3600")
    try:
        from .. import public_data_backups
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "UNAVAILABLE", "validation_status": "UNAVAILABLE",
            "evidence_class": "UNAVAILABLE",
            "reason": f"binance aggTrades unavailable ({type(exc).__name__}: {exc})",
            "horizon": "trade_level_recent_aggtrades",
            "provenance": {"provider": "binance-public", "endpoint": "/api/v3/aggTrades", "symbol": symbol},
        }
    if bucket_seconds is None and pages == 1:
        try:
            trades, provenance = public_data_backups.binance_aggtrades(symbol, limit=limit)
        except Exception as exc:  # provider seam: surface as unavailable, never fabricate
            return {
                "status": "UNAVAILABLE", "validation_status": "UNAVAILABLE",
                "evidence_class": "UNAVAILABLE",
                "reason": f"binance aggTrades unavailable ({type(exc).__name__}: {exc})",
                "horizon": "trade_level_recent_aggtrades",
                "provenance": {"provider": "binance-public", "endpoint": "/api/v3/aggTrades", "symbol": symbol},
            }
        return trade_level_kyle_from_prints(trades, provenance)
    # Paginated bucketed window. Page 1 (no fromId) returns the most recent
    # prints; later pages step backwards: fromId = first_seen_id - page_size
    # returns the preceding page of older prints.
    all_trades: list[Any] = []
    seen_ids: set[int] = set()
    from_id: int | None = None
    base_provenance: dict[str, Any] = {}
    truncated_by_error = False
    for page_index in range(pages):
        try:
            page_trades, provenance = public_data_backups.binance_aggtrades(
                symbol, limit=MAX_TRADE_FLOW_LIMIT, from_id=from_id,
            )
        except Exception:  # noqa: BLE001 - first-page failure is UNAVAILABLE; later truncation is labelled
            if not all_trades:
                return {
                    "status": "UNAVAILABLE", "validation_status": "UNAVAILABLE",
                    "evidence_class": "UNAVAILABLE",
                    "reason": "binance aggTrades unavailable on first window page",
                    "horizon": f"{bucket_seconds}s_buckets" if bucket_seconds else "trade_level_recent_aggtrades",
                    "provenance": {"provider": "binance-public", "endpoint": "/api/v3/aggTrades", "symbol": symbol},
                }
            truncated_by_error = True
            break
        base_provenance = provenance
        fresh = []
        for trade in page_trades:
            agg_id = getattr(trade, "agg_id", None)
            if agg_id is not None and agg_id in seen_ids:
                continue
            if agg_id is not None:
                seen_ids.add(agg_id)
            fresh.append(trade)
        if not fresh:
            break
        all_trades.extend(fresh)
        if len(page_trades) < MAX_TRADE_FLOW_LIMIT:
            break
        first_id = getattr(page_trades[0], "agg_id", None)
        if first_id is None or first_id <= 0:
            break
        from_id = max(0, first_id - MAX_TRADE_FLOW_LIMIT)
        _ = page_index
    all_trades.sort(key=lambda t: (t.timestamp, getattr(t, "agg_id", 0) or 0))
    window_provenance = {
        **base_provenance,
        "mode": "bucketed_paginated_window" if bucket_seconds else "trade_level_paginated_window",
        "pages_requested": pages,
        "trade_count": len(all_trades),
        "first_trade_at": all_trades[0].timestamp.isoformat() if all_trades else None,
        "last_trade_at": all_trades[-1].timestamp.isoformat() if all_trades else None,
        "window_truncated_by_provider_error": truncated_by_error,
    }
    if bucket_seconds is None:
        return trade_level_kyle_from_prints(all_trades, window_provenance)
    buckets = aggregate_trade_buckets(all_trades, bucket_seconds=bucket_seconds)
    window_provenance["complete_bucket_count"] = len(buckets)
    return bucketed_kyle_from_buckets(buckets, window_provenance)


def calibrate_instrument(
    dataset: dict[str, Any],
    *,
    symbol: str,
    order_book: list[dict[str, Any]] | None = None,
    signed_order_flow: list[float] | None = None,
    impact_observations: list[dict[str, Any]] | None = None,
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

    contract_meta = prov.get("contract_metadata") or {}
    volume_metrics = None
    if volumes.size >= MIN_VOLUME_OBSERVATIONS:
        adv = float(np.mean(volumes))
        vol_std = float(np.std(volumes, ddof=1))
        vol_cv = vol_std / adv if adv > 0 else None
        volume_autocorr = sv.ljung_box(np.log(volumes), lags=min(8, max(1, volumes.size // 5)))
        volume_perm = _permutation_autocorr_p(np.log(volumes), n_perm=999, seed=seed)
        autocorr_p = volume_perm["p_value"] if volume_perm["p_value"] is not None else volume_autocorr["p_value"]
        autocorr_detected = autocorr_p is not None and autocorr_p < alpha
        if autocorr_detected and volumes.size >= 40:
            block = max(5, min(20, volumes.size // 10))
            block_means = np.array([np.mean(volumes[i:i + block]) for i in range(0, volumes.size - block + 1, block)])
            vol_bootstrap = sv.bootstrap_confidence_interval(block_means, n_boot=n_boot, alpha=alpha, seed=seed)
            ci_method = f"percentile_bootstrap_of_non_overlapping_block_means_block_{block}"
        else:
            vol_bootstrap = sv.bootstrap_confidence_interval(volumes, n_boot=n_boot, alpha=alpha, seed=seed)
            ci_method = "iid_percentile_bootstrap"
        volume_metrics = {
            "classification": "OBSERVED",
            "volume_units": contract_meta.get("volume_unit") or "provider_reported_units",
            "contract_multiplier": contract_meta.get("contract_multiplier"),
            "multiplier_unit": contract_meta.get("multiplier_unit"),
            "multiplier_source": contract_meta.get("multiplier_source"),
            "not_executable_liquidity": True,
            "average_daily_volume": adv,
            "rolling_20_average_volume": float(np.mean(volumes[-20:])),
            "volume_std": vol_std,
            "volume_coefficient_of_variation": vol_cv,
            "bootstrap_ci_95": {"lower": vol_bootstrap["lower"], "upper": vol_bootstrap["upper"],
                                "method": ci_method, "autocorrelation_aware": autocorr_detected,
                                "seed": seed, "bootstrap_samples": n_boot},
            "volume_autocorrelation": {
                "statistic": volume_autocorr["statistic"],
                "p_value": autocorr_p,
                "p_value_method": volume_perm["method"],
                "parametric_ljung_box_p_value": volume_autocorr["p_value"],
                "p_value_approximation": volume_perm["approximation"],
                "autocorrelation_detected_at_alpha": autocorr_detected,
            },
            "quality": volume_diag,
        }

    turnover_metrics = None
    if volume_metrics and currency and units and ("per share" in units.lower() or "per unit" in units.lower()):
        turnovers = closes[-volumes.size:] * volumes
        turnover_metrics = {
            "classification": "DERIVED",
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
        sqrt_coeff = calibrate_square_root_coefficient(
            impact_observations, n_boot=n_boot, seed=seed, alpha=alpha,
        )
        coefficient = float(sqrt_coeff["coefficient"])
        sqrt_impact = []
        for p in PARTICIPATION_LEVELS:
            base = microstructure.square_root_impact(
                order_shares=adv * p, average_daily_volume=adv,
                daily_volatility=daily_vol, price=float(closes[-1]), coefficient=coefficient,
            )
            sqrt_impact.append({
                "participation_rate": p,
                "order_shares": adv * p,
                **base,
                "classification": "MODEL_ESTIMATE",
                "participation_interpretation": "simulation assumption, not a recommended trading rate",
            })
        ac = microstructure.almgren_chriss(
            shares=adv * 0.05, daily_volume=adv, volatility=daily_vol,
            eta=eta, gamma=gamma, risk_aversion=risk_aversion, horizon_days=1.0, slices=10,
        )
        ac_sensitivity = _almgren_chriss_sensitivity(
            shares=adv * 0.05, adv=adv, volatility=daily_vol,
            eta=eta, gamma=gamma, risk_aversion=risk_aversion,
        )
        impact = {
            "classification": "MODEL_ESTIMATE",
            "volatility_source": "OBSERVED_HISTORICAL_RETURNS",
            "square_root_coefficient_calibration": sqrt_coeff,
            "square_root_impact": sqrt_impact,
            "almgren_chriss": {
                "classification": "MODEL_ESTIMATE",
                "temporary_impact_cost": ac["temporary_impact_cost"],
                "permanent_impact_cost": ac["permanent_impact_cost"],
                "timing_risk_penalty": ac["timing_risk_penalty"],
                "total_estimated_cost": ac["total_estimated_cost"],
                "assumed_eta": eta, "assumed_gamma": gamma,
                "assumed_risk_aversion": risk_aversion,
                "coefficient_classification": "ASSUMPTION",
                "calibration_status": "UNVALIDATED_UNCALIBRATED_COEFFICIENTS",
                "parameter_sensitivity": ac_sensitivity,
                "reason": "no verified execution cost prints to calibrate eta/gamma",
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
        arch = (
            sv.arch_lm_test(in_sample, lags=min(5, max(1, len(in_sample) // 10)))
            if len(in_sample) >= 30 else {"statistic": None, "p_value": None}
        )
        vol_split_volumes = volumes[:volumes.size - len(holdout)] if volumes.size >= len(holdout) else volumes
        holdout_volumes = volumes[-len(holdout):] if volumes.size >= len(holdout) else np.asarray([])
        in_sample_adv = float(np.mean(vol_split_volumes)) if vol_split_volumes.size else None
        holdout_adv = float(np.mean(holdout_volumes)) if holdout_volumes.size else None
        oos = {
            "chronological_split": "in_sample_volatility_only_holdout_evaluation",
            "lookahead_guard": True,
            "in_sample_daily_volatility": insample_vol,
            "holdout_daily_volatility": holdout_vol,
            "volatility_ratio": holdout_vol / insample_vol if insample_vol > 0 else None,
            "in_sample_average_daily_volume": in_sample_adv,
            "holdout_average_daily_volume": holdout_adv,
            "adv_ratio": holdout_adv / in_sample_adv if in_sample_adv and holdout_adv is not None else None,
            "in_sample_arch_lm": {"statistic": arch["statistic"], "p_value": arch["p_value"]},
            "sample_adequate": len(in_sample) >= 30 and len(holdout) >= 20,
            "status": "PARTIALLY_VALIDATED" if len(in_sample) >= 30 and len(holdout) >= 20 else "INSUFFICIENT_DATA",
        }
    rolling_stability = None
    if volumes.size >= 60 and returns.size >= 60:
        window = min(60, volumes.size // 3)
        blocks = []
        for start in range(0, volumes.size - window + 1, window):
            end = start + window
            blocks.append({
                "start": start, "end": end,
                "average_daily_volume": float(np.mean(volumes[start:end])),
                "daily_volatility": float(np.std(returns[start:end], ddof=1)),
            })
        if len(blocks) >= 2:
            advs = [b["average_daily_volume"] for b in blocks if b["average_daily_volume"] > 0]
            vols = [b["daily_volatility"] for b in blocks if b["daily_volatility"] > 0]
            rolling_stability = {
                "classification": "DERIVED",
                "windows": blocks,
                "adv_coefficient_of_variation": float(np.std(advs, ddof=1) / np.mean(advs)) if len(advs) > 1 else None,
                "volatility_coefficient_of_variation": float(np.std(vols, ddof=1) / np.mean(vols)) if len(vols) > 1 else None,
                "status": "PARTIALLY_VALIDATED" if len(blocks) >= 3 else "UNVALIDATED",
            }

    walk_forward = walk_forward_volatility_validation(returns, n_boot=n_boot, seed=seed)
    tests = []
    if volume_metrics and volume_metrics["volume_autocorrelation"]["p_value"] is not None:
        tests.append({
            "instrument": symbol, "test": "volume_lag1_autocorrelation_permutation",
            "p_value": volume_metrics["volume_autocorrelation"]["p_value"],
            "method": volume_metrics["volume_autocorrelation"]["p_value_method"],
            "observations": volumes.size, "sample_adequate": volumes.size >= MIN_VOLUME_OBSERVATIONS,
        })
    if oos and oos["sample_adequate"]:
        tests.append({
            "instrument": symbol, "test": "in_sample_arch_lm",
            "p_value": oos["in_sample_arch_lm"]["p_value"],
            "method": "asymptotic_chi2_approximate",
            "observations": int(len(returns) * 0.7), "sample_adequate": True,
        })

    model_confidence = "low"
    if volume_metrics and oos and oos["sample_adequate"] and book["available"] and kyle:
        model_confidence = "moderate"
    elif volume_metrics and oos and oos["sample_adequate"]:
        model_confidence = "low_to_moderate"

    sqrt_cal = impact["square_root_coefficient_calibration"] if impact else None
    model_comparison = {
        "basis": "models compared only where their input requirements are satisfied; unavailable inputs are never substituted",
        "models": [
            {
                "model": "square_root_impact",
                "evidence_class": (
                    "DERIVED" if sqrt_cal and sqrt_cal["status"] in {"VALIDATED", "PARTIALLY_VALIDATED"}
                    else "ASSUMPTION" if impact else "UNAVAILABLE"
                ),
                "validation_status": sqrt_cal["status"] if sqrt_cal else "UNAVAILABLE",
                "coefficient_calibration_status": sqrt_cal["status"] if sqrt_cal else "UNAVAILABLE",
                "sample_size": sqrt_cal.get("observations") if sqrt_cal else 0,
                "estimation_period": (
                    {"observations": sqrt_cal.get("estimation_observations")}
                    if sqrt_cal and "estimation_observations" in sqrt_cal else None
                ),
                "evaluation_period": (
                    {"observations": sqrt_cal.get("evaluation_observations")}
                    if sqrt_cal and "evaluation_observations" in sqrt_cal else None
                ),
                "error_metrics": (
                    {
                        "rmse_bps": (sqrt_cal.get("out_of_sample") or {}).get("rmse_bps"),
                        "mae_bps": (sqrt_cal.get("out_of_sample") or {}).get("mae_bps"),
                        "mape": (sqrt_cal.get("out_of_sample") or {}).get("mape"),
                        "rmse_bps_least_squares": (sqrt_cal.get("out_of_sample") or {}).get("rmse_bps_least_squares"),
                    }
                    if sqrt_cal and sqrt_cal.get("out_of_sample") else "UNAVAILABLE"
                ),
                "confidence_interval": sqrt_cal.get("bootstrap_ci_95") if sqrt_cal else None,
                "estimator_comparison": sqrt_cal.get("estimator_comparison") if sqrt_cal else None,
                "limitations": (
                    sqrt_cal.get("limitations") or [sqrt_cal.get("reason", "no verified execution prints")]
                    if sqrt_cal else ["requires verified positive volume and historical volatility"]
                ),
            },
            {
                "model": "almgren_chriss",
                "evidence_class": "MODEL_ESTIMATE" if impact else "UNAVAILABLE",
                "validation_status": "UNVALIDATED_UNCALIBRATED_COEFFICIENTS" if impact else "UNAVAILABLE",
                "coefficient_calibration_status": "UNVALIDATED_UNCALIBRATED_COEFFICIENTS" if impact else "UNAVAILABLE",
                "sample_size": observations if impact else 0,
                "estimation_period": {"start": period.get("start"), "end": period.get("end")} if impact else None,
                "evaluation_period": None,
                "error_metrics": "UNAVAILABLE",
                "error_reason": "no verified execution cost prints to measure prediction error",
                "confidence_interval": None,
                "parameter_sensitivity": (impact["almgren_chriss"].get("parameter_sensitivity") if impact else None),
                "limitations": [
                    "eta/gamma/risk aversion are documented assumptions in implementation units, not empirically calibrated from fills.",
                    "Linear temporary/permanent impact is a modelling choice; measured impact is closer to square-root in size.",
                ],
            },
            {
                "model": "kyle_lambda",
                "evidence_class": "DERIVED" if kyle else "UNAVAILABLE",
                "validation_status": "PARTIALLY_VALIDATED" if kyle and (kyle.get("r_squared") or 0) >= 0.1 else ("UNVALIDATED" if kyle else "UNAVAILABLE"),
                "coefficient_calibration_status": "DERIVED_FROM_SIGNED_FLOW" if kyle else "UNAVAILABLE",
                "sample_size": len(signed_order_flow) if isinstance(signed_order_flow, (list, tuple)) else 0,
                "estimation_period": {"observations": len(signed_order_flow) if isinstance(signed_order_flow, (list, tuple)) else 0},
                "evaluation_period": None,
                "error_metrics": {"r_squared": kyle.get("r_squared")} if kyle else "UNAVAILABLE",
                "confidence_interval": None,
                "limitations": (
                    ["OLS slope of price changes on signed order flow; weak R-squared means weak evidence."]
                    if kyle else ["verified signed order flow unavailable; never inferred from candle volume"]
                ),
            },
        ],
    }

    return {
        "instrument": symbol,
        "status": "CALIBRATED_RESEARCH_ESTIMATE",
        "provider": source,
        "provider_symbol": (prov.get("provider_symbols") or [None])[0],
        "data_status": status,
        "observation_count": observations,
        "historical_period": {"start": period.get("start"), "end": period.get("end")},
        "retrieval_timestamp": dataset.get("retrieval_timestamp"),
        "currency": currency, "units": units,
        "contract_metadata": contract_meta or None,
        "data_quality": {
            "min_observations": MIN_OBSERVATIONS,
            "min_positive_volume_observations": MIN_VOLUME_OBSERVATIONS,
            "sample_adequate": observations >= MIN_OBSERVATIONS and volumes.size >= MIN_VOLUME_OBSERVATIONS,
            "missing_intervals": (dataset.get("diagnostics") or {}).get("missing_candles"),
            "duplicate_observations": (dataset.get("diagnostics") or {}).get("duplicate_observations"),
            "ohlc_consistent": (dataset.get("diagnostics") or {}).get("ohlc_consistent"),
        },
        "provenance": {
            "instrument": symbol,
            "provider": source,
            "provider_symbols": prov.get("provider_symbols") or [],
            "source": prov.get("provider_source"),
            "event_timestamp_start": period.get("start"),
            "event_timestamp_end": period.get("end"),
            "retrieval_timestamp": dataset.get("retrieval_timestamp"),
            "interval": dataset.get("interval"),
            "frequency": dataset.get("interval"),
            "currency": currency,
            "units": units,
            "status": status,
            "data_origin": dataset.get("data_origin"),
            "observation_count": observations,
            "missing_intervals": (dataset.get("diagnostics") or {}).get("missing_candles"),
            "duplicate_observations": (dataset.get("diagnostics") or {}).get("multi_source_timestamps"),
        },
        "data_quality_warnings": warnings,
        "unavailable_measurements": unavailable,
        "observed": {
            "classification": "OBSERVED",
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
        "model_comparison": model_comparison,
        "rolling_calibration_stability": rolling_stability,
        "out_of_sample_validation": oos,
        "walk_forward_volatility_validation": walk_forward,
        "model_confidence": model_confidence,
        "coefficient_calibration_status": (
            impact["square_root_coefficient_calibration"]["status"]
            if impact else "UNVALIDATED_UNCALIBRATED_COEFFICIENTS"
        ),
        "validation_status": (
            "UNVALIDATED_UNCALIBRATED_COEFFICIENTS"
            if impact and impact["square_root_coefficient_calibration"]["status"] in {
                "UNVALIDATED_UNCALIBRATED_COEFFICIENTS", "INSUFFICIENT_DATA",
            } else ("PARTIALLY_VALIDATED" if impact else "INSUFFICIENT_DATA")
        ),
        "metric_classifications": {
            "last_close": "OBSERVED", "historical_daily_volatility": "DERIVED",
            "annualized_realized_volatility": "DERIVED", "volume": "OBSERVED" if volume_metrics else "UNAVAILABLE",
            "turnover": "DERIVED" if turnover_metrics else "UNAVAILABLE",
            "spread": "OBSERVED" if book["available"] else "UNAVAILABLE",
            "order_book_depth": "OBSERVED" if book["available"] else "UNAVAILABLE",
            "kyle_lambda": "DERIVED" if kyle else "UNAVAILABLE",
            "trade_level_kyle_lambda": "UNAVAILABLE",
            "square_root_coefficient": (
                "DERIVED" if impact and impact["square_root_coefficient_calibration"]["status"] in {"VALIDATED", "PARTIALLY_VALIDATED"}
                else "ASSUMPTION" if impact else "UNAVAILABLE"
            ),
            "square_root_impact": "MODEL_ESTIMATE" if impact else "UNAVAILABLE",
            "almgren_chriss_temporary_impact": "MODEL_ESTIMATE" if impact else "UNAVAILABLE",
            "almgren_chriss_permanent_impact": "MODEL_ESTIMATE" if impact else "UNAVAILABLE",
            "eta_gamma_risk_aversion": "ASSUMPTION" if impact else "UNAVAILABLE",
            "execution_impact_coefficients": "UNAVAILABLE",
        },
        "capacity_disclaimer": CAPACITY_DISCLAIMER,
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
    impact_observations_by_symbol: dict[str, list[dict[str, Any]]] | None = None,
    eta: float = DEFAULT_ETA,
    gamma: float = DEFAULT_GAMMA,
    risk_aversion: float = DEFAULT_RISK_AVERSION,
    n_boot: int = 500,
    seed: int = 202712,
    fdr_alpha: float = 0.05,
    allow_provider_fetch: bool = False,
    discovery: dict[str, Any] | None = None,
    include_trade_level_kyle: bool = False,
    trade_flow_limit: int = 1000,
    trade_bucket_seconds: int | None = None,
    trade_window_pages: int = 1,
) -> dict[str, Any]:
    """Universe-wide capacity calibration with per-instrument isolation and FDR.

    Each instrument is resolved independently from its own verified history.
    Duplicates, invalid specs and provider failures are excluded with explicit
    reasons and never corrupt eligible instruments or the aggregate summary.
    """
    if not isinstance(instruments, list) or not 1 <= len(instruments) <= MAX_UNIVERSE_INSTRUMENTS:
        raise CapacityDataError(f"instruments must contain between 1 and {MAX_UNIVERSE_INSTRUMENTS} specs")
    validate_universe_parameters(eta=eta, gamma=gamma, risk_aversion=risk_aversion,
                                 n_boot=n_boot, seed=seed, fdr_alpha=fdr_alpha)
    if isinstance(trade_flow_limit, bool) or not isinstance(trade_flow_limit, int) or not 100 <= trade_flow_limit <= MAX_TRADE_FLOW_LIMIT:
        raise CapacityDataError(f"trade_flow_limit must be between 100 and {MAX_TRADE_FLOW_LIMIT}")
    if isinstance(trade_window_pages, bool) or not isinstance(trade_window_pages, int) or not 1 <= trade_window_pages <= MAX_TRADE_WINDOW_PAGES:
        raise CapacityDataError(f"trade_window_pages must be between 1 and {MAX_TRADE_WINDOW_PAGES}")
    if trade_bucket_seconds is not None and (
        isinstance(trade_bucket_seconds, bool) or not isinstance(trade_bucket_seconds, int) or not 5 <= trade_bucket_seconds <= 3600
    ):
        raise CapacityDataError("trade_bucket_seconds must be an integer between 5 and 3600")
    for name, mapping in (("order_book_by_symbol", order_book_by_symbol),
                          ("signed_flow_by_symbol", signed_flow_by_symbol),
                          ("impact_observations_by_symbol", impact_observations_by_symbol)):
        if mapping is not None and (not isinstance(mapping, dict) or len(mapping) > MAX_UNIVERSE_INSTRUMENTS):
            raise CapacityDataError(f"{name} must be a mapping with at most {MAX_UNIVERSE_INSTRUMENTS} entries")
    for symbol, snapshots in (order_book_by_symbol or {}).items():
        if not isinstance(snapshots, list) or len(snapshots) > MAX_ORDER_BOOK_SNAPSHOTS:
            raise CapacityDataError(f"order_book for {symbol} must contain at most {MAX_ORDER_BOOK_SNAPSHOTS} snapshots")
        for snapshot in snapshots:
            if isinstance(snapshot, dict):
                for side in ("bids", "asks"):
                    levels = snapshot.get(side)
                    if isinstance(levels, list) and len(levels) > MAX_ORDER_BOOK_LEVELS:
                        raise CapacityDataError(f"order_book {side} for {symbol} must contain at most {MAX_ORDER_BOOK_LEVELS} levels")
    for name, mapping in (("signed_flow_by_symbol", signed_flow_by_symbol),
                          ("impact_observations_by_symbol", impact_observations_by_symbol)):
        for symbol, series in (mapping or {}).items():
            if not isinstance(series, list) or len(series) > MAX_SERIES_OBSERVATIONS:
                raise CapacityDataError(f"{name} series for {symbol} must contain at most {MAX_SERIES_OBSERVATIONS} observations")
    books = order_book_by_symbol or {}
    flows = signed_flow_by_symbol or {}
    impacts = impact_observations_by_symbol or {}
    rows, tests, excluded = [], [], []
    seen: set[tuple[str, str]] = set()
    for raw_spec in instruments:
        spec, error = _normalize_universe_spec(raw_spec)
        symbol = str(spec.get("symbol") or spec.get("instrument") or "UNKNOWN")
        group = spec.get("market_group") or ""
        key = (group, symbol)
        if error or key in seen:
            reason = error or "duplicate instrument in calibration universe"
            reason_row = {
                "instrument": symbol, "status": "UNAVAILABLE", "reason": reason,
                "market_group": group or None, "provider": None, "observation_count": 0,
                "unavailable_measurements": ["all_capacity_metrics"], "tests": [],
                "validation_status": "UNAVAILABLE",
                "metric_classifications": {k: "UNAVAILABLE" for k in METRIC_CLASSIFICATIONS},
                "capacity_disclaimer": CAPACITY_DISCLAIMER,
            }
            rows.append(reason_row)
            excluded.append({"instrument": symbol, "market_group": group or None, "reason": reason})
            continue
        seen.add(key)
        try:
            dataset = quant_data.load_verified_history(
                symbol=symbol,
                interval=spec["interval"],
                limit=spec["limit"],
                min_observations=MIN_OBSERVATIONS,
                market_group=spec["market_group"],
                allow_provider_fetch=allow_provider_fetch or spec["allow_provider_fetch"],
            )
            row = calibrate_instrument(
                dataset, symbol=symbol, order_book=books.get(symbol),
                signed_order_flow=flows.get(symbol), impact_observations=impacts.get(symbol),
                eta=eta, gamma=gamma,
                risk_aversion=risk_aversion, n_boot=n_boot, seed=seed, alpha=fdr_alpha,
            )
            row["market_group"] = spec["market_group"]
            row["catalog_source"] = spec.get("source")
            if include_trade_level_kyle:
                trade_kyle = fetch_trade_level_kyle(
                    symbol, limit=trade_flow_limit,
                    bucket_seconds=trade_bucket_seconds, pages=trade_window_pages,
                )
                row["trade_level_kyle_lambda"] = trade_kyle
                row["metric_classifications"]["trade_level_kyle_lambda"] = trade_kyle.get("evidence_class", "UNAVAILABLE")
        except QuantResearchError as exc:
            row = {
                "instrument": symbol, "status": "UNAVAILABLE", "reason": str(exc),
                "market_group": spec["market_group"], "provider": None, "observation_count": 0,
                "unavailable_measurements": ["all_capacity_metrics"], "tests": [],
                "validation_status": "UNAVAILABLE",
                "metric_classifications": {k: "UNAVAILABLE" for k in METRIC_CLASSIFICATIONS},
                "capacity_disclaimer": CAPACITY_DISCLAIMER,
            }
        if row["status"] != "CALIBRATED_RESEARCH_ESTIMATE":
            excluded.append({"instrument": symbol, "market_group": spec["market_group"],
                             "reason": row.get("reason", "insufficient verified observations")})
        rows.append(row)
        tests.extend(row.get("tests", []))

    fdr, eligible_tests, excluded_tests = _apply_fdr_family(tests, alpha=fdr_alpha)
    for test in eligible_tests + excluded_tests:
        for row in rows:
            if row["instrument"] == test["instrument"]:
                row.setdefault("fdr_tests", []).append(test)
    calibrated = [r for r in rows if r["status"] == "CALIBRATED_RESEARCH_ESTIMATE"]
    disc = discovery or {}
    coverage = {
        "total_instruments_discovered": disc.get("total_discovered", len(instruments)),
        "instruments_with_verified_observations": sum(1 for r in calibrated if r["observation_count"] >= MIN_OBSERVATIONS),
        "instruments_eligible_for_calibration": len(calibrated),
        "instruments_excluded": len(excluded),
        "instruments_insufficient_samples": sum(
            1 for r in rows if r["status"] == "UNAVAILABLE"
            and any(term in r.get("reason", "").lower() for term in ("insufficient", "sample", "no verified bars"))
        ),
        "instruments_missing_volume": sum(
            1 for r in calibrated if r["metric_classifications"]["volume"] == "UNAVAILABLE"
        ) + sum(1 for r in rows if r["status"] == "UNAVAILABLE"),
        "instruments_missing_spread": sum(
            1 for r in calibrated if r["metric_classifications"]["spread"] == "UNAVAILABLE"
        ) + sum(1 for r in rows if r["status"] == "UNAVAILABLE"),
        "instruments_missing_depth": sum(
            1 for r in calibrated if r["metric_classifications"]["order_book_depth"] == "UNAVAILABLE"
        ) + sum(1 for r in rows if r["status"] == "UNAVAILABLE"),
        "instruments_successful_oos": sum(
            1 for r in calibrated if (r.get("out_of_sample_validation") or {}).get("sample_adequate")
        ),
        "instruments_with_walk_forward": sum(
            1 for r in calibrated if (r.get("walk_forward_volatility_validation") or {}).get("status") == "PARTIALLY_VALIDATED"
        ),
        "excluded_instruments": excluded,
        "discovery": disc,
        "by_market": disc.get("by_market") or {
            group: sum(1 for r in rows if (r.get("market_group") or "unspecified") == group)
            for group in sorted({str(r.get("market_group") or "unspecified") for r in rows})
        },
    }
    volumes = [(r["observed"].get("volume") or {}).get("average_daily_volume") for r in calibrated]
    turnovers = [(r["observed"].get("turnover") or {}).get("average_daily_turnover") for r in calibrated]
    ann_vols = [r["observed"]["annualized_realized_volatility"] for r in calibrated]
    aggregates = {
        "basis": "eligible_instruments_only",
        "sample_size": len(calibrated),
        "mean_average_daily_volume": float(np.mean(volumes)) if any(v is not None for v in volumes) else None,
        "mean_annualized_realized_volatility": float(np.mean(ann_vols)) if ann_vols else None,
        "total_average_daily_turnover": float(np.sum(turnovers)) if any(t is not None for t in turnovers) else None,
        "instruments_with_verified_volume": sum(1 for v in volumes if v is not None),
        "instruments_with_verified_turnover": sum(1 for t in turnovers if t is not None),
        "instruments_with_verified_spread": sum(1 for r in calibrated if r["metric_classifications"]["spread"] == "OBSERVED"),
        "instruments_with_verified_depth": sum(1 for r in calibrated if r["metric_classifications"]["order_book_depth"] == "OBSERVED"),
        "instruments_with_trade_level_kyle": sum(
            1 for r in calibrated if (r.get("trade_level_kyle_lambda") or {}).get("status") == "CALCULATED"
        ),
        "status_counts": {
            s: sum(1 for r in rows if r["status"] == s or r.get("validation_status") == s)
            for s in CALIBRATION_STATUSES
        },
        "fdr_discoveries": fdr["discoveries"],
    }
    return result_envelope("capacity_impact_calibration", {
        "calibration_version": CALIBRATION_VERSION,
        "instrument": (rows[0]["instrument"] if len(rows) == 1 else "multi_instrument_universe"),
        "instruments_requested": len(instruments),
        "instruments_calibrated": len(calibrated),
        "instruments_unavailable": len(rows) - len(calibrated),
        "coverage": coverage,
        "aggregates": aggregates,
        "instruments": rows,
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
                "provider_symbol": r.get("provider_symbol"),
                "observation_count": r["observation_count"],
                "annualized_volatility": r["observed"]["annualized_realized_volatility"],
                "average_daily_volume": (r["observed"].get("volume") or {}).get("average_daily_volume"),
                "average_daily_turnover": (r["observed"].get("turnover") or {}).get("average_daily_turnover"),
                "square_root_coefficient_status": r["coefficient_calibration_status"],
                "square_root_estimator_ratio": (
                    (((r.get("derived_estimates") or {}).get("impact") or {}).get("square_root_coefficient_calibration") or {}).get("estimator_comparison") or {}
                ).get("ratio_least_squares_to_median"),
                "model_validation_statuses": {
                    m["model"]: m["validation_status"] for m in (r.get("model_comparison") or {}).get("models", [])
                },
                "almgren_chriss_calibration_status": "UNVALIDATED_UNCALIBRATED_COEFFICIENTS",
                "walk_forward_status": (r.get("walk_forward_volatility_validation") or {}).get("status"),
                "model_confidence": r["model_confidence"],
                "validation_status": r["validation_status"],
                "metric_classifications": r["metric_classifications"],
            }
            for r in calibrated
        ],
        "capacity_disclaimer": CAPACITY_DISCLAIMER,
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
