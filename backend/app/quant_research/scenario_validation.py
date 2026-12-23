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
from ..quant_research.foundation import QuantResearchError, as_1d_array, result_envelope

VALIDATION_VERSION = "mc-walkforward-validation-1.0.0"


def _binomial_two_sided_p(count: int, total: int, probability: float) -> float | None:
    if total < 5 or probability <= 0 or probability >= 1:
        return None
    expected = total * probability
    sd = math.sqrt(total * probability * (1.0 - probability))
    if sd <= 1e-12:
        return None
    z = max(0.0, abs(count - expected) - 0.5) / sd
    return float(math.erfc(z / math.sqrt(2.0)))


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
    tp_p = _binomial_two_sided_p(realized_tp_total, total_holdout, simulated_tp)
    sl_p = _binomial_two_sided_p(realized_sl_total, total_holdout, simulated_sl)
    tests = []
    for label, p_value in (("tp_calibration", tp_p), ("sl_calibration", sl_p)):
        if p_value is not None:
            tests.append({"symbol": symbol, "test": label, "p_value": p_value})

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
        "status": "VALIDATED",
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
            "Approximate binomial normal p-values; single-provider small-sample holdouts are noisy.",
            "No trade, execution, slippage beyond linear cost_bps, or live market claim.",
        ],
    }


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
) -> dict[str, Any]:
    """Validate scenarios across multiple verified instruments with FDR control."""
    if not isinstance(instruments, list) or not instruments or len(instruments) > 25:
        raise QuantResearchError("instruments must contain between 1 and 25 specifications")
    if not isinstance(fdr_alpha, (int, float)) or not 0.001 <= fdr_alpha <= 0.2:
        raise QuantResearchError("fdr_alpha must be between 0.001 and 0.2")
    rows = []
    all_tests: list[dict[str, Any]] = []
    for spec in instruments:
        symbol = str(spec.get("symbol") or "").strip().upper()
        if not symbol or len(symbol) > 32:
            rows.append({
                "symbol": symbol or "UNKNOWN", "status": "UNAVAILABLE",
                "reason": "invalid symbol", "tests": [],
            })
            continue
        try:
            dataset = quant_data.load_verified_history(
                symbol=symbol,
                interval=str(spec.get("interval") or "1d"),
                limit=int(spec.get("limit") or 500),
                min_observations=30,
                market_group=spec.get("market_group"),
                allow_provider_fetch=allow_provider_fetch or bool(spec.get("allow_provider_fetch")),
            )
            row = walk_forward_instrument_validation(
                dataset, symbol=symbol, horizon=horizon, tp_pct=tp_pct, sl_pct=sl_pct,
                n_simulations=n_simulations, model=model, seed=seed, cost_bps=cost_bps,
                capacity_usd=capacity_usd, windows=windows,
            )
        except QuantResearchError as exc:
            row = {
                "symbol": symbol, "status": "UNAVAILABLE", "reason": str(exc),
                "provenance": None, "tests": [],
            }
        rows.append(row)
        all_tests.extend(row.get("tests", []))

    fdr = stat_arb.benjamini_hochberg_fdr([t["p_value"] for t in all_tests], alpha=fdr_alpha) if all_tests else {
        "q_values": [], "discoveries": 0, "alpha": fdr_alpha, "method": "benjamini_hochberg",
    }
    for index, test in enumerate(all_tests):
        test["q_value"] = fdr["q_values"][index]
        test["significant_after_fdr"] = test["q_value"] <= fdr_alpha
        for row in rows:
            if row["symbol"] == test["symbol"]:
                row.setdefault("fdr_tests", []).append(test)
    validated = [r for r in rows if r["status"] == "VALIDATED"]
    return result_envelope("walk_forward_scenario_validation", {
        "validation_version": VALIDATION_VERSION,
        "model_version": se.MODEL_VERSION,
        "model": model,
        "horizon": horizon,
        "scenario_count": n_simulations,
        "instruments_requested": len(instruments),
        "instruments_validated": len(validated),
        "instruments_unavailable": len(rows) - len(validated),
        "instruments": rows,
        "multiple_testing_control": fdr,
        "summary": {
            "mean_tp_calibration_error": float(np.mean([r["tp_calibration_error"] for r in validated])) if validated else None,
            "mean_sl_calibration_error": float(np.mean([r["sl_calibration_error"] for r in validated])) if validated else None,
            "total_transaction_cost_usd": sum((r.get("turnover_capacity") or {}).get("transaction_cost_usd", 0.0) for r in validated),
            "discoveries_after_fdr": fdr["discoveries"],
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
