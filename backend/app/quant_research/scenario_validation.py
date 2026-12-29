"""Multi-instrument walk-forward calibration for Monte Carlo scenarios.

Reuses ``quant_research.data`` (verified historical bars),
``scenario_engine.evaluate_scenario`` (path-ordered TP/SL simulation),
``stat_arb`` (S-score, turnover sizing, Benjamini-Hochberg FDR) and
``foundation.result_envelope``. Missing or failed providers produce explicit
UNAVAILABLE rows; no observation or probability is fabricated.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

import numpy as np

from ..quant_research import data as quant_data
from ..quant_research import scenario_engine as se
from ..quant_research import stat_arb
from ..quant_research import statistical_validation as sv
from ..quant_research.foundation import QuantResearchError, as_1d_array, result_envelope

VALIDATION_VERSION = "mc-walkforward-validation-1.0.0"


MAX_EXACT_BINOMIAL_TRIALS = 2000


def _binomial_p_value(count: int, total: int, probability: float) -> dict[str, Any]:
    """Exact two-sided binomial p-value when feasible; normal approximation otherwise."""
    if total < 5 or not (0 < probability < 1) or count < 0 or count > total:
        return {"p_value": None, "method": "UNAVAILABLE", "approximation": "UNAVAILABLE", "exact": False}
    if total <= MAX_EXACT_BINOMIAL_TRIALS:
        log_p, log_q = math.log(probability), math.log1p(-probability)
        log_n_factorial = math.lgamma(total + 1)
        def _log_mass(k: int) -> float:
            return (log_n_factorial - math.lgamma(k + 1) - math.lgamma(total - k + 1)
                    + k * log_p + (total - k) * log_q)
        observed = _log_mass(count)
        tail = sum(math.exp(_log_mass(k)) for k in range(total + 1) if _log_mass(k) <= observed + 1e-12)
        return {
            "p_value": float(min(1.0, max(0.0, tail))),
            "method": "exact_binomial_two_sided",
            "approximation": "EXACT_DISCRETE_TEST",
            "exact": True,
            "observations": total,
        }
    expected = total * probability
    sd = math.sqrt(total * probability * (1.0 - probability))
    if sd <= 1e-12:
        return {"p_value": None, "method": "UNAVAILABLE", "approximation": "UNAVAILABLE", "exact": False}
    z = max(0.0, abs(count - expected) - 0.5) / sd
    return {
        "p_value": float(math.erfc(z / math.sqrt(2.0))),
        "method": "normal_approximation_with_continuity_correction",
        "approximation": "APPROXIMATE_NORMAL",
        "exact": False,
        "observations": total,
    }


def _binomial_two_sided_p(count: int, total: int, probability: float) -> float | None:
    return _binomial_p_value(count, total, probability)["p_value"]


def _dataset_provenance(dataset: dict[str, Any]) -> dict[str, Any]:
    p = dataset.get("provenance") or {}
    period = dataset.get("observation_period") or {}
    return {
        "provider": p.get("provider_source"),
        "status": p.get("status"),
        "event_timestamp_start": period.get("start"),
        "event_timestamp_end": period.get("end"),
        "retrieval_timestamp": dataset.get("retrieval_timestamp"),
        "currency": p.get("currency"),
        "units": p.get("units"),
        "data_classification": dataset.get("data_classification"),
        "data_origin": dataset.get("data_origin", "stored_verified_bars"),
    }


def walk_forward_instrument_validation(
    dataset: dict[str, Any],
    *,
    symbol: str,
    horizon: int = 20,
    tp_pct: float = 2.0,
    sl_pct: float = 1.0,
    n_simulations: int = 1000,
    model: str = "gbm",
    seed: int = 202712,
    cost_bps: float = 5.0,
    capacity_usd: float = 1_000_000.0,
    windows: int = 3,
    train_fraction: float = 0.7,
) -> dict[str, Any]:
    """Chronological walk-forward calibration and capacity diagnostics for one symbol."""
    returns = as_1d_array(dataset.get("returns"), "returns", min_length=30)
    if isinstance(windows, bool) or not isinstance(windows, int) or not 1 <= windows <= 10:
        raise QuantResearchError("windows must be between 1 and 10")
    if not isinstance(train_fraction, (int, float)) or not 0.4 <= train_fraction <= 0.9:
        raise QuantResearchError("train_fraction must be between 0.4 and 0.9")
    if not isinstance(capacity_usd, (int, float)) or capacity_usd <= 0:
        raise QuantResearchError("capacity_usd must be positive")

    # Deterministic per-symbol seed without calling Python's unstable hash().
    symbol_offset = int.from_bytes(symbol.upper().encode("utf-8")[:4], "big") % 100_000
    fold_seed = (seed + symbol_offset) % (2**32)
    folds = []
    for index in range(windows):
        split = int(len(returns) * (train_fraction - (windows - 1 - index) * 0.05))
        split = max(30, min(len(returns) - max(5, horizon), split))
        train = returns[:split]
        holdout = returns[split:split + max(horizon, 5)]
        if train.size < 30 or holdout.size < 5:
            continue
        scenario = se.evaluate_scenario(
            train,
            instrument=symbol,
            direction="long",
            entry_price=100.0,
            tp_pct=tp_pct,
            sl_pct=sl_pct,
            horizons=[horizon],
            n_simulations=n_simulations,
            model=model,
            seed=fold_seed + index,
            cost_bps=cost_bps,
            provenance=_dataset_provenance(dataset),
            sensitivity=False,
            audit=False,
            out_of_sample_returns=holdout,
        )
        primary = scenario["horizon_results"][0]
        calibration = scenario["out_of_sample_validation"]["calibration"]
        realized = scenario["out_of_sample_validation"]["realized"]
        folds.append({
            "fold": index + 1,
            "train_observations": int(train.size),
            "holdout_observations": int(realized["total"]),
            "simulated_tp_probability": calibration["simulated_tp_probability"],
            "simulated_sl_probability": calibration["simulated_sl_probability"],
            "realized_tp_rate": scenario["out_of_sample_validation"]["realized_tp_rate"],
            "realized_sl_rate": scenario["out_of_sample_validation"]["realized_sl_rate"],
            "realized_tp_count": realized["tp_count"],
            "realized_sl_count": realized["sl_count"],
            "sample_adequate": calibration["sample_adequate"],
            "expected_return": primary["expected_return"],
            "expected_shortfall_95": primary["expected_shortfall_95"],
            "lookahead_guard": {
                **scenario["simulation"]["lookahead_guard"],
                "disjoint_holdout": True,
                "train_end_before_holdout_start": True,
            },
        })
    if not folds:
        return {
            "symbol": symbol, "status": "UNAVAILABLE",
            "reason": "insufficient chronological observations for walk-forward validation",
            "provenance": _dataset_provenance(dataset),
            "tests": [],
        }

    realized_tp_total = sum(f["realized_tp_count"] for f in folds)
    realized_sl_total = sum(f["realized_sl_count"] for f in folds)
    total_holdout = sum(f["holdout_observations"] for f in folds)
    simulated_tp = float(np.mean([f["simulated_tp_probability"] for f in folds]))
    simulated_sl = float(np.mean([f["simulated_sl_probability"] for f in folds]))
    realized_tp_rate = realized_tp_total / total_holdout if total_holdout else 0.0
    realized_sl_rate = realized_sl_total / total_holdout if total_holdout else 0.0
    tp_p_info = _binomial_p_value(realized_tp_total, total_holdout, simulated_tp)
    sl_p_info = _binomial_p_value(realized_sl_total, total_holdout, simulated_sl)
    tp_p, sl_p = tp_p_info["p_value"], sl_p_info["p_value"]
    folds_adequate_count = sum(1 for f in folds if f["sample_adequate"])
    tests = []
    for label, info in (("tp_calibration", tp_p_info), ("sl_calibration", sl_p_info)):
        tests.append({
            "symbol": symbol, "test": label, "p_value": info["p_value"],
            "method": info["method"], "approximation": info["approximation"],
            "exact": info["exact"], "observations": info.get("observations", total_holdout),
            "sample_adequate": total_holdout >= 20 and info["p_value"] is not None,
        })
    sufficient = total_holdout >= 20 and any(t["sample_adequate"] for t in tests)
    base_status = (
        "VALIDATED" if folds_adequate_count == len(folds)
        else "PARTIALLY_VALIDATED" if sufficient
        else "INSUFFICIENT_DATA"
    )

    scores = [v for v in stat_arb.ou_s_score(returns, window=min(20, max(5, len(returns) // 5)))["scores"] if v is not None]
    turnover_result = None
    if len(scores) >= 2:
        sized = stat_arb.turnover_penalized_sizing(
            scores, returns[-len(scores):], cost_bps=cost_bps, capacity_usd=capacity_usd,
        )
        turnover_result = {
            "turnover": sized["turnover"],
            "transaction_cost_rate": sized["transaction_cost_rate"],
            "transaction_cost_usd": sized["transaction_cost_usd"],
            "gross_return": sized["gross_return"],
            "net_return": sized["net_return"],
            "capacity_usd": capacity_usd,
            "no_trade_band": 0.5,
        }
    return {
        "symbol": symbol,
        "status": base_status,
        "validation_status": base_status,
        "calibration_status": base_status,
        "folds_with_adequate_holdout": folds_adequate_count,
        "evidence_threshold": "holdout>=20, exact/approx binomial calibration test and no FDR-significant miscalibration",
        "data_classification": "HISTORICAL_VERIFIED_PROVIDER_SIMULATION_CALIBRATION",
        "model": model,
        "model_version": se.MODEL_VERSION,
        "validation_version": VALIDATION_VERSION,
        "fold_count": len(folds),
        "holdout_observations": total_holdout,
        "simulated_tp_probability": simulated_tp,
        "simulated_sl_probability": simulated_sl,
        "realized_tp_rate": realized_tp_rate,
        "realized_sl_rate": realized_sl_rate,
        "tp_calibration_error": simulated_tp - realized_tp_rate,
        "sl_calibration_error": simulated_sl - realized_sl_rate,
        "calibration_p_values": {"tp_calibration": tp_p, "sl_calibration": sl_p},
        "turnover_capacity": turnover_result,
        "provenance": _dataset_provenance(dataset),
        "data_quality": dataset.get("diagnostics", {}),
        "folds": folds,
        "tests": tests,
        "limitations": [
            "Walk-forward folds use historical returns only; simulation outputs are not forecasts.",
            "Exact two-sided binomial p-values for <=2000 holdout observations; normal approximation with continuity correction beyond that. Small single-provider holdouts remain noisy.",
            "No trade, execution, slippage beyond linear cost_bps, or live market claim.",
        ],
    }


def validate_scenario_parameters(
    *,
    horizon: int,
    tp_pct: float,
    sl_pct: float,
    n_simulations: int,
    model: str,
    seed: int,
    cost_bps: float,
    capacity_usd: float,
    windows: int,
    fdr_alpha: float,
) -> None:
    """Validate all scenario parameters before touching instruments or data."""
    if isinstance(horizon, bool) or not isinstance(horizon, int) or not 1 <= horizon <= 500:
        raise QuantResearchError("horizon must be an integer between 1 and 500")
    for name, value in (("tp_pct", tp_pct), ("sl_pct", sl_pct)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 < value <= 100:
            raise QuantResearchError(f"{name} must be between 0 and 100")
    if model not in se.ALLOWED_MODELS:
        raise QuantResearchError(f"unsupported simulation model: {model}")
    if isinstance(n_simulations, bool) or n_simulations not in se.ALLOWED_SCENARIO_COUNTS:
        raise QuantResearchError("n_simulations must be 1000, 5000 or 10000")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise QuantResearchError("seed must be an integer between 0 and 2**32-1")
    if isinstance(cost_bps, bool) or not isinstance(cost_bps, (int, float)) or not math.isfinite(cost_bps) or not 0 <= cost_bps <= 500:
        raise QuantResearchError("cost_bps must be between 0 and 500")
    if isinstance(capacity_usd, bool) or not isinstance(capacity_usd, (int, float)) or not math.isfinite(capacity_usd) or not 0 < capacity_usd <= 1e12:
        raise QuantResearchError("capacity_usd must be a finite positive number <= 1e12")
    if isinstance(windows, bool) or not isinstance(windows, int) or not 1 <= windows <= 10:
        raise QuantResearchError("windows must be between 1 and 10")
    if isinstance(fdr_alpha, bool) or not isinstance(fdr_alpha, (int, float)) or not math.isfinite(fdr_alpha) or not 0.001 <= fdr_alpha <= 0.2:
        raise QuantResearchError("fdr_alpha must be between 0.001 and 0.2")


def validate_scenario_universe(
    instruments: list[dict[str, Any]],
    *,
    horizon: int = 20,
    tp_pct: float = 2.0,
    sl_pct: float = 1.0,
    n_simulations: int = 1000,
    model: str = "gbm",
    seed: int = 202712,
    cost_bps: float = 5.0,
    capacity_usd: float = 1_000_000.0,
    windows: int = 3,
    allow_provider_fetch: bool = False,
    fdr_alpha: float = 0.05,
    discovery: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate scenarios across multiple verified instruments with FDR control.

    Each instrument is resolved independently; duplicate or invalid specs are
    excluded with explicit reasons and never corrupt eligible rows.
    """
    if not isinstance(instruments, list) or not 1 <= len(instruments) <= quant_data.MAX_UNIVERSE_INSTRUMENTS:
        raise QuantResearchError(f"instruments must contain between 1 and {quant_data.MAX_UNIVERSE_INSTRUMENTS} specifications")
    validate_scenario_parameters(
        horizon=horizon, tp_pct=tp_pct, sl_pct=sl_pct, n_simulations=n_simulations,
        model=model, seed=seed, cost_bps=cost_bps, capacity_usd=capacity_usd,
        windows=windows, fdr_alpha=fdr_alpha,
    )
    rows = []
    excluded: list[dict[str, Any]] = []
    all_tests: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for raw_spec in instruments:
        spec, error = quant_data.normalize_instrument_spec(raw_spec, default_limit=500)
        symbol = str(spec.get("symbol") or spec.get("instrument") or "UNKNOWN")
        group = spec.get("market_group") or ""
        key = (group, symbol)
        if error or key in seen:
            reason = error or "duplicate instrument in validation universe"
            rows.append({
                "symbol": symbol, "market_group": group or None, "status": "UNAVAILABLE",
                "validation_status": "UNAVAILABLE", "reason": reason,
                "provenance": None, "tests": [],
            })
            excluded.append({"instrument": symbol, "market_group": group or None, "reason": reason})
            continue
        seen.add(key)
        try:
            dataset = quant_data.load_verified_history(
                symbol=symbol,
                interval=spec["interval"],
                limit=spec["limit"],
                min_observations=quant_data.MIN_UNIVERSE_OBSERVATIONS,
                market_group=spec["market_group"],
                allow_provider_fetch=allow_provider_fetch or spec["allow_provider_fetch"],
            )
            row = walk_forward_instrument_validation(
                dataset, symbol=symbol, horizon=horizon, tp_pct=tp_pct, sl_pct=sl_pct,
                n_simulations=n_simulations, model=model, seed=seed, cost_bps=cost_bps,
                capacity_usd=capacity_usd, windows=windows,
            )
            row["market_group"] = spec["market_group"]
            row["catalog_source"] = spec.get("source")
        except QuantResearchError as exc:
            row = {
                "symbol": symbol, "market_group": spec["market_group"], "status": "UNAVAILABLE",
                "validation_status": "UNAVAILABLE", "reason": str(exc),
                "provenance": None, "tests": [],
            }
        if row["status"] == "UNAVAILABLE":
            excluded.append({"instrument": symbol, "market_group": spec["market_group"],
                             "reason": row.get("reason", "unavailable")})
        rows.append(row)
        all_tests.extend(row.get("tests", []))

    fdr, eligible_tests, excluded_tests = sv.apply_fdr_family(
        all_tests, alpha=fdr_alpha, symbol_key="symbol",
    )
    for test in eligible_tests + excluded_tests:
        for row in rows:
            if row["symbol"] == test["symbol"]:
                row.setdefault("fdr_tests", []).append(test)
    for row in rows:
        if row["status"] == "UNAVAILABLE":
            continue
        row_tests = [t for t in row.get("fdr_tests", []) if t.get("q_value") is not None]
        row["fdr_discoveries"] = sum(1 for t in row_tests if t["significant_after_fdr"])
        if row["status"] == "INSUFFICIENT_DATA":
            row["validation_status"] = "INSUFFICIENT_DATA"
        elif row["fdr_discoveries"] > 0:
            row["status"] = "UNVALIDATED"
            row["validation_status"] = "UNVALIDATED"
            row["calibration_status"] = "UNVALIDATED"
        else:
            row["validation_status"] = row["status"]
            row["calibration_status"] = row["status"]
    validated = [r for r in rows if r["status"] in {"VALIDATED", "PARTIALLY_VALIDATED"}]
    disc = discovery or {}
    coverage = {
        "total_instruments_discovered": disc.get("total_discovered", len(instruments)),
        "instruments_with_verified_observations": sum(1 for r in rows if r["status"] != "UNAVAILABLE"),
        "instruments_validated_or_partial": len(validated),
        "instruments_unvalidated": sum(1 for r in rows if r["status"] == "UNVALIDATED"),
        "instruments_insufficient_data": sum(1 for r in rows if r["status"] == "INSUFFICIENT_DATA"),
        "instruments_unavailable": sum(1 for r in rows if r["status"] == "UNAVAILABLE"),
        "instruments_excluded": len(excluded),
        "instruments_successful_oos": sum(
            1 for r in rows if (r.get("holdout_observations") or 0) >= 20 and r["status"] != "UNAVAILABLE"
        ),
        "excluded_instruments": excluded,
        "discovery": disc,
        "by_market": disc.get("by_market") or {
            group: sum(1 for r in rows if (r.get("market_group") or "unspecified") == group)
            for group in sorted({str(r.get("market_group") or "unspecified") for r in rows})
        },
    }
    return result_envelope("walk_forward_scenario_validation", {
        "validation_version": VALIDATION_VERSION,
        "model_version": se.MODEL_VERSION,
        "model": model,
        "horizon": horizon,
        "scenario_count": n_simulations,
        "instruments_requested": len(instruments),
        "instruments_validated": len(validated),
        "instruments_unvalidated": sum(1 for r in rows if r["status"] == "UNVALIDATED"),
        "instruments_unavailable": sum(1 for r in rows if r["status"] == "UNAVAILABLE"),
        "coverage": coverage,
        "validation_status_counts": {
            s: sum(1 for r in rows if r["status"] == s)
            for s in ("VALIDATED", "PARTIALLY_VALIDATED", "UNVALIDATED", "INSUFFICIENT_DATA", "UNAVAILABLE")
        },
        "instruments": rows,
        "multiple_testing_control": fdr,
        "summary": {
            "mean_tp_calibration_error": float(np.mean([r["tp_calibration_error"] for r in validated])) if validated else None,
            "mean_sl_calibration_error": float(np.mean([r["sl_calibration_error"] for r in validated])) if validated else None,
            "total_transaction_cost_usd": sum((r.get("turnover_capacity") or {}).get("transaction_cost_usd", 0.0) for r in validated),
            "discoveries_after_fdr": fdr["discoveries"],
            "fdr_tests_entered": fdr["tests_entered"],
            "fdr_tests_excluded": fdr["tests_excluded"],
            "fdr_p_value_methods": fdr["p_value_methods"],
            "fdr_p_value_exactness": fdr["p_value_exactness"],
        },
        "data_classification": "HISTORICAL_VERIFIED_PROVIDER_SIMULATION_CALIBRATION",
        "assumptions": [
            "Chronological walk-forward folds prevent lookahead in parameter estimation.",
            "Simulated TP/SL probabilities are model-derived, not verified predictions.",
            "Multiple-testing FDR controls family-wise false discovery across instrument calibration tests.",
        ],
        "limitations": [
            "Historical calibration does not guarantee future performance.",
            "Missing providers remain UNAVAILABLE and are excluded from FDR, never replaced with estimates.",
        ],
    }, inputs={"instruments": [r["symbol"] for r in rows], "horizon": horizon,
               "n_simulations": n_simulations, "model": model, "seed": seed, "fdr_alpha": fdr_alpha})
