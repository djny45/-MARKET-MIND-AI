"""Monte Carlo trade-scenario intelligence engine (research-only).

Evaluates a framed trade setup across many simulated price paths using
GBM, historical/bootstrap, block-bootstrap, regime-conditioned, fat-tailed
and GARCH volatility-clustering models. All probabilities are model-derived
from caller-supplied or verified historical returns; no live order, broker
connection, guaranteed return or fabricated observation exists here.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Any

import numpy as np

from ..audit_jsonl import append_record
from ..workers import list_workers
from .data import load_verified_history
from .foundation import QuantResearchError, as_1d_array, result_envelope

MODEL_VERSION = "mc-scenario-engine-1.0.0"
ALLOWED_SCENARIO_COUNTS = (1_000, 5_000, 10_000)
ALLOWED_MODELS = (
    "gbm", "historical_bootstrap", "block_bootstrap",
    "regime_conditioned", "fat_tailed", "volatility_clustering",
)
_WORKER_IDS = {worker["id"] for worker in list_workers()}


class ScenarioValidationError(QuantResearchError):
    """Raised for invalid scenario configuration or unavailable evidence."""


def _rng(seed: int) -> np.random.Generator:
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise ScenarioValidationError("seed must be an integer between 0 and 2**32-1")
    return np.random.default_rng(seed)


def _histogram(values: np.ndarray, bins: int = 12) -> list[dict[str, float]]:
    if values.size == 0:
        return []
    counts, edges = np.histogram(values, bins=bins)
    return [{"from": float(edges[i]), "to": float(edges[i + 1]), "count": int(counts[i])} for i in range(len(counts))]


def _mean_ci(values: np.ndarray, z: float = 1.96) -> dict[str, float | None]:
    if values.size == 0:
        return {"lower": None, "upper": None}
    mean = float(np.mean(values))
    se = float(np.std(values, ddof=1)) / math.sqrt(values.size) if values.size > 1 else 0.0
    return {"lower": mean - z * se, "upper": mean + z * se}


def _proportion_ci(count: int, total: int, z: float = 1.96) -> dict[str, float | None]:
    if total <= 0:
        return {"lower": None, "upper": None}
    p = count / total
    se = math.sqrt(max(p * (1 - p), 0.0) / total)
    return {"lower": max(0.0, p - z * se), "upper": min(1.0, p + z * se)}


def _estimate_garch(returns: np.ndarray) -> dict[str, float]:
    """Bounded GARCH(1,1) quasi-MLE on in-sample returns; alpha+beta<1."""
    var0 = max(float(np.var(returns, ddof=1)), 1e-12)
    omega0 = var0 * 0.05
    best = {"omega": omega0, "alpha": 0.10, "beta": 0.80, "nll": float("inf")}
    for alpha in (0.03, 0.08, 0.12, 0.18):
        for beta in (0.60, 0.72, 0.80, 0.85):
            persistence = alpha + beta
            if persistence >= 0.96:
                continue
            omega = var0 * (1.0 - persistence)
            variance = np.empty(returns.size)
            variance[0] = var0
            for i in range(1, returns.size):
                variance[i] = omega + alpha * returns[i - 1] ** 2 + beta * variance[i - 1]
            variance = np.maximum(variance, 1e-12)
            nll = 0.5 * float(np.sum(np.log(variance) + returns ** 2 / variance))
            if nll < best["nll"]:
                best = {"omega": omega, "alpha": alpha, "beta": beta, "nll": nll}
    return best


def simulate_paths(
    returns: np.ndarray,
    *,
    model: str,
    n_simulations: int,
    horizons: list[int],
    seed: int,
    block_size: int = 5,
    volatility_multiplier: float = 1.0,
    student_t_df: float = 4.0,
    regime_window: int = 20,
    garch_params: dict[str, float] | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Return simulated relative price paths (n_simulations, max_horizon+1)."""
    if model not in ALLOWED_MODELS:
        raise ScenarioValidationError(f"unsupported simulation model: {model}")
    if n_simulations not in ALLOWED_SCENARIO_COUNTS:
        raise ScenarioValidationError("n_simulations must be 1000, 5000 or 10000")
    if not isinstance(horizons, list) or not horizons or any(
        isinstance(h, bool) or not isinstance(h, int) or h < 1 or h > 5000 for h in horizons
    ):
        raise ScenarioValidationError("horizons must be positive integers up to 5000")
    if not isinstance(volatility_multiplier, (int, float)) or not 0.1 <= volatility_multiplier <= 5.0:
        raise ScenarioValidationError("volatility_multiplier must be between 0.1 and 5.0")
    if not isinstance(block_size, int) or not 1 <= block_size <= 60:
        raise ScenarioValidationError("block_size must be between 1 and 60")
    if isinstance(student_t_df, bool) or not isinstance(student_t_df, (int, float)) or not math.isfinite(student_t_df) or not 2 < student_t_df <= 1000:
        raise ScenarioValidationError("student_t_df must be greater than 2 and at most 1000")
    if isinstance(regime_window, bool) or not isinstance(regime_window, int) or not 2 <= regime_window <= 5000:
        raise ScenarioValidationError("regime_window must be an integer between 2 and 5000")
    if returns.size < 10:
        raise ScenarioValidationError("at least 10 historical returns are required for simulation")

    rng = _rng(seed)
    max_h = max(horizons)
    sigma = max(float(np.std(returns, ddof=1)), 1e-8) * volatility_multiplier
    mu = float(np.mean(returns))
    meta: dict[str, Any] = {"model": model, "seed": seed, "scenario_count": n_simulations}

    if model == "gbm":
        shocks = rng.normal(mu - 0.5 * sigma ** 2, sigma, size=(n_simulations, max_h))
        simulated = np.exp(np.cumsum(shocks, axis=1))
    elif model == "historical_bootstrap":
        picks = rng.integers(0, returns.size, size=(n_simulations, max_h))
        simulated = np.exp(np.cumsum(returns[picks] * volatility_multiplier, axis=1))
    elif model == "block_bootstrap":
        n_blocks = math.ceil(max_h / block_size)
        starts = rng.integers(0, max(1, returns.size - block_size), size=(n_simulations, n_blocks))
        draw = np.empty((n_simulations, n_blocks * block_size))
        for col in range(n_blocks):
            start = starts[:, col]
            indices = (start[:, None] + np.arange(block_size)[None, :]) % returns.size
            draw[:, col * block_size:(col + 1) * block_size] = returns[indices]
        simulated = np.exp(np.cumsum(draw[:, :max_h] * volatility_multiplier, axis=1))
        meta["block_size"] = block_size
    elif model == "regime_conditioned":
        window = min(regime_window, max(5, returns.size // 4))
        vols = np.array([
            float(np.std(returns[max(0, i - window):i + 1], ddof=1)) if i >= window else sigma
            for i in range(returns.size)
        ])
        cutoff = float(np.median(vols))
        regimes = (vols >= cutoff).astype(int)
        current = int(regimes[-1])
        selected = returns[regimes == current]
        if selected.size < 5:
            selected = returns
        picks = rng.integers(0, selected.size, size=(n_simulations, max_h))
        simulated = np.exp(np.cumsum(selected[picks] * volatility_multiplier, axis=1))
        meta.update({"regime": "high_volatility" if current else "low_volatility", "regime_window": window,
                     "regime_cutoff_volatility": cutoff})
    elif model == "fat_tailed":
        standardized = (returns - mu) / max(float(np.std(returns, ddof=1)), 1e-8)
        t_shocks = rng.standard_t(student_t_df, size=(n_simulations, max_h)) * math.sqrt((student_t_df - 2) / student_t_df)
        simulated = np.exp(np.cumsum(mu + sigma * (standardized.mean() + t_shocks), axis=1))
        meta["student_t_df"] = student_t_df
    else:  # volatility_clustering (GARCH 1,1)
        params = _estimate_garch(returns) if garch_params is None else garch_params
        if not isinstance(params, dict) or not {"omega", "alpha", "beta"} <= set(params):
            raise ScenarioValidationError("GARCH parameters must include omega, alpha and beta")
        raw_garch = (params["omega"], params["alpha"], params["beta"])
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in raw_garch):
            raise ScenarioValidationError("GARCH parameters must be finite numbers")
        omega, alpha, beta = (float(v) for v in raw_garch)
        if alpha + beta >= 1.0 or min(omega, alpha, beta) < 0:
            raise ScenarioValidationError("GARCH parameters must be non-negative with alpha+beta<1")
        variance = np.empty((n_simulations, max_h))
        variance[:, 0] = max(float(np.var(returns, ddof=1)), omega / max(1e-9, 1 - alpha - beta))
        shocks = np.empty((n_simulations, max_h))
        for step in range(max_h):
            z = rng.standard_normal(n_simulations)
            shocks[:, step] = z * np.sqrt(variance[:, step]) * volatility_multiplier
            if step + 1 < max_h:
                variance[:, step + 1] = omega + alpha * (shocks[:, step] ** 2) + beta * variance[:, step]
        simulated = np.exp(np.cumsum(mu - 0.5 * shocks ** 2 + shocks, axis=1))
        meta["garch_params"] = {"omega": omega, "alpha": alpha, "beta": beta}

    paths = np.concatenate([np.ones((n_simulations, 1)), simulated], axis=1)
    meta["distribution_diagnostics"] = _distribution_diagnostics(paths)
    return paths, meta


def _distribution_diagnostics(paths: np.ndarray) -> dict[str, float | None]:
    """Descriptive tail and dependence diagnostics on simulated log returns."""
    step_returns = np.diff(np.log(paths), axis=1)
    flat = step_returns.ravel()
    if flat.size < 10:
        return {"excess_kurtosis": None, "lag1_return_autocorrelation": None, "lag1_squared_return_autocorrelation": None}
    mean = float(np.mean(flat))
    variance = float(np.var(flat))
    excess_kurtosis = (
        float(np.mean(((flat - mean) ** 4) / variance ** 2) - 3.0)
        if variance > 1e-18 else None
    )
    a, b = step_returns[:, :-1].ravel(), step_returns[:, 1:].ravel()
    sa, sb = a ** 2, b ** 2
    def corr(x: np.ndarray, y: np.ndarray) -> float | None:
        dx, dy = x - x.mean(), y - y.mean()
        denom = math.sqrt(float(np.sum(dx * dx) * np.sum(dy * dy)))
        return float(np.sum(dx * dy) / denom) if denom > 1e-18 else None
    return {
        "excess_kurtosis": excess_kurtosis,
        "lag1_return_autocorrelation": corr(a, b),
        "lag1_squared_return_autocorrelation": corr(sa, sb),
    }


def _first_touch_steps(
    paths: np.ndarray, entry: float, target: float, stop: float, direction: str,
) -> tuple[np.ndarray, np.ndarray]:
    """First resolution step (1..T), 0 if unresolved, -1 if ambiguous gap.

    If a single simulated interval spans both TP and SL, ordering is unknown;
    it is reported as ambiguous rather than guessed.
    """
    n_sim, steps = paths.shape
    touch = np.zeros(n_sim, dtype=int)
    outcome = np.zeros(n_sim, dtype=int)  # 0 unresolved, 1 target, 2 stop, -1 ambiguous
    levels = paths * entry
    for t in range(1, steps):
        unresolved = touch == 0
        if not np.any(unresolved):
            break
        prev, curr = levels[unresolved, t - 1], levels[unresolved, t]
        low, high = np.minimum(prev, curr), np.maximum(prev, curr)
        eps = max(1e-9, entry * 1e-12)
        hit_target = (target >= low - eps) & (target <= high + eps)
        hit_stop = (stop >= low - eps) & (stop <= high + eps)
        idx = np.flatnonzero(unresolved)
        ambiguous = idx[hit_target & hit_stop]
        tp_only = idx[hit_target & ~hit_stop]
        sl_only = idx[hit_stop & ~hit_target]
        if ambiguous.size:
            touch[ambiguous] = -(t + 1)  # negative encodes ambiguous gap at step t+1
            outcome[ambiguous] = -1
        if tp_only.size:
            touch[tp_only] = t
            outcome[tp_only] = 1
        if sl_only.size:
            touch[sl_only] = t
            outcome[sl_only] = 2
    return touch, outcome


def _max_drawdown(paths: np.ndarray) -> np.ndarray:
    running_peak = np.maximum.accumulate(paths, axis=1)
    drawdown = (paths - running_peak) / running_peak
    return -np.min(drawdown, axis=1)


def summarize_order_flow_evidence(
    order_flow: dict[str, Any] | None = None,
    *,
    ohlcv: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Reuse verified order-flow/liquidity/SMC modules; never fabricate fields.

    Accepts either raw verified inputs (trades, L2 bids/asks, OHLCV) that are
    processed by the existing research modules, or already-computed numeric
    evidence from a verified upstream. Missing components stay UNAVAILABLE.
    """
    from ..liquidity_indicators import calculate_volume_profile
    from ..market_structure import analyze_market_structure
    from ..orderflow_research import aggregate_trade_footprint, order_book_imbalance

    flow = order_flow if isinstance(order_flow, dict) else {}
    evidence: dict[str, Any] = {}
    components: dict[str, str] = {}

    if isinstance(flow.get("trades"), list) and flow.get("trades") and flow.get("price_tick") is not None:
        fp = aggregate_trade_footprint(flow["trades"], price_tick=float(flow["price_tick"]),
                                       bucket_seconds=int(flow.get("bucket_seconds", 60)))
        summary = fp["summary"]
        denom = max(summary["total_volume"], 1e-12)
        evidence["footprint_delta"] = summary["delta"] / denom
        evidence["cvd"] = summary["cumulative_delta"] / denom
        components["footprint"] = "exchange_aggressor_trade_footprint_v1"
        components["cvd"] = "exchange_aggressor_trade_footprint_v1"
    elif flow.get("footprint_delta") is not None:
        evidence["footprint_delta"] = float(flow["footprint_delta"])
        components["footprint"] = "verified_caller_supplied"
    elif flow.get("cvd") is not None:
        evidence["cvd"] = float(flow["cvd"])
        components["cvd"] = "verified_caller_supplied"

    if isinstance(flow.get("bids"), list) and isinstance(flow.get("asks"), list) and flow["bids"] and flow["asks"]:
        imb = order_book_imbalance(flow["bids"], flow["asks"], depth_levels=int(flow.get("depth_levels", 10)))
        evidence["order_book_imbalance"] = imb["imbalance"]
        components["order_book_imbalance"] = "level2_depth_imbalance_v1"
    elif flow.get("order_book_imbalance") is not None:
        evidence["order_book_imbalance"] = float(flow["order_book_imbalance"])
        components["order_book_imbalance"] = "verified_caller_supplied"

    ohlcv_data = ohlcv if isinstance(ohlcv, dict) else flow.get("ohlcv")
    if isinstance(ohlcv_data, dict) and all(isinstance(ohlcv_data.get(k), list) for k in ("high", "low", "close", "volume")):
        high, low, close, volume = (ohlcv_data[k] for k in ("high", "low", "close", "volume"))
        profile = calculate_volume_profile(high, low, close, volume)
        if profile["poc"] is not None and close[-1] > 0:
            evidence["poc_distance_pct"] = (profile["poc"] - close[-1]) / close[-1] * 100.0
            evidence["heatmap_poc_distance_pct"] = evidence["poc_distance_pct"]
        if profile["value_area_high"] is not None and profile["value_area_low"] is not None and close[-1] > 0:
            evidence["heatmap_value_area_width_pct"] = (
                profile["value_area_high"] - profile["value_area_low"]
            ) / close[-1] * 100.0
        smc = analyze_market_structure(high, low, close)
        trend = smc["latest_confirmed_trend"]
        evidence["smc_trend"] = 1.0 if trend == "bullish" else -1.0 if trend == "bearish" else 0.0
        components["volume_profile"] = "typical_price_per_bar_volume_assignment"
        components["liquidity_heatmap"] = "typical_price_per_bar_volume_assignment_ohlcv_approximation"
        components["smc"] = "market_structure_confirmed_pivots_v1"
        if len(volume) >= 10 and float(np.mean(volume[:-1])) > 0:
            evidence["volume_ratio"] = float(volume[-1] / np.mean(volume[:-1]) - 1.0)
            components["volume_ratio"] = "ohlcv_volume_vs_prior_mean"

    for key in ("volume_ratio", "liquidity_depth", "smc_trend"):
        if key in flow and flow[key] is not None and key not in evidence:
            evidence[key] = float(flow[key])
            components[key] = "verified_caller_supplied"

    if "footprint_delta" not in evidence and "cvd" not in evidence:
        evidence["footprint_status"] = "UNAVAILABLE"
    return {
        "status": "VERIFIED_EVIDENCE" if any(k not in ("footprint_status",) for k in evidence) else "UNAVAILABLE",
        "evidence": evidence,
        "components": components,
        "unavailable_note": "Missing order-flow/liquidity components remain unavailable; no values are fabricated.",
    }


def evaluate_scenario(
    returns: Any,
    *,
    instrument: str,
    direction: str = "long",
    entry_price: float = 100.0,
    tp_pct: float = 2.0,
    sl_pct: float = 1.0,
    horizons: list[int] | None = None,
    n_simulations: int = 1000,
    model: str = "gbm",
    seed: int = 202712,
    cost_bps: float = 5.0,
    volatility_multiplier: float = 1.0,
    block_size: int = 5,
    student_t_df: float = 4.0,
    regime_window: int = 20,
    garch_params: dict[str, float] | None = None,
    provenance: dict[str, Any] | None = None,
    order_flow: dict[str, Any] | None = None,
    ohlcv: dict[str, Any] | None = None,
    historical_outcomes: dict[str, Any] | None = None,
    out_of_sample_returns: Any = None,
    sensitivity: bool = True,
    audit: bool = True,
) -> dict[str, Any]:
    """Run a complete research scenario evaluation with Bayesian updating."""
    r = as_1d_array(returns, "returns", min_length=10)
    if np.any(r <= -1):
        raise ScenarioValidationError("returns must be greater than -1")
    direction = str(direction).strip().lower()
    if direction not in ("long", "short"):
        raise ScenarioValidationError("direction must be long or short")
    if not isinstance(entry_price, (int, float)) or not math.isfinite(entry_price) or entry_price <= 0:
        raise ScenarioValidationError("entry_price must be positive")
    if not isinstance(tp_pct, (int, float)) or not isinstance(sl_pct, (int, float)) or tp_pct <= 0 or sl_pct <= 0 or tp_pct > 100 or sl_pct > 100:
        raise ScenarioValidationError("tp_pct and sl_pct must be between 0 and 100")
    if direction == "long" and sl_pct >= 100 - 1e-9:
        raise ScenarioValidationError("long SL must remain above zero")
    if direction == "short" and sl_pct >= 100 - 1e-9:
        raise ScenarioValidationError("short SL must remain finite")
    if not isinstance(cost_bps, (int, float)) or not 0 <= cost_bps <= 500:
        raise ScenarioValidationError("cost_bps must be between 0 and 500")
    horizons = horizons or [20]
    holdout_arr = (
        as_1d_array(out_of_sample_returns, "out_of_sample_returns", min_length=5)
        if out_of_sample_returns is not None else None
    )
    # Lookahead guard: if the supplied holdout is the tail of `returns`, remove
    # it before estimating simulation parameters and generating paths.
    holdout_excluded = False
    sim_returns = r
    if holdout_arr is not None and holdout_arr.size < r.size and np.allclose(
        r[-holdout_arr.size:], holdout_arr, rtol=1e-9, atol=1e-12,
    ):
        sim_returns = r[:-holdout_arr.size]
        holdout_excluded = True
    if sim_returns.size < 10:
        raise ScenarioValidationError("insufficient in-sample returns after excluding holdout")
    paths, sim_meta = simulate_paths(
        sim_returns, model=model, n_simulations=n_simulations, horizons=horizons, seed=seed,
        block_size=block_size, volatility_multiplier=volatility_multiplier,
        student_t_df=student_t_df, regime_window=regime_window, garch_params=garch_params,
    )
    target = entry_price * (1.0 + tp_pct / 100.0 if direction == "long" else 1.0 - tp_pct / 100.0)
    stop = entry_price * (1.0 - sl_pct / 100.0 if direction == "long" else 1.0 + sl_pct / 100.0)
    touch, outcome = _first_touch_steps(paths, entry_price, target, stop, direction)
    cost_rate = 2.0 * cost_bps / 10_000.0
    sign = 1.0 if direction == "long" else -1.0

    horizon_results = []
    for horizon in sorted(set(horizons)):
        terminal = paths[:, horizon]
        raw_terminal = sign * (terminal - 1.0) - cost_rate
        active = outcome == 0
        tp_at_h = (touch > 0) & (touch <= horizon) & (outcome == 1)
        sl_at_h = (touch > 0) & (touch <= horizon) & (outcome == 2)
        ambiguous_at_h = (touch < 0) & (-touch <= horizon)
        neither_at_h = ~(tp_at_h | sl_at_h | ambiguous_at_h)
        # Net return on resolved paths uses TP/SL level minus cost; unresolved uses terminal.
        net = np.where(
            tp_at_h, sign * (target / entry_price - 1.0) - cost_rate,
            np.where(sl_at_h, sign * (stop / entry_price - 1.0) - cost_rate, raw_terminal),
        )
        es_cut = float(np.percentile(net, 5)) if net.size else 0.0
        tail = net[net <= es_cut]
        drawdowns = _max_drawdown(paths[:, :horizon + 1])
        horizon_results.append({
            "horizon_steps": horizon,
            "tp_probability": float(np.mean(tp_at_h)),
            "sl_probability": float(np.mean(sl_at_h)),
            "neither_probability": float(np.mean(neither_at_h)),
            "ambiguous_gap_probability": float(np.mean(ambiguous_at_h)),
            "confidence_intervals_95": {
                "tp_probability": _proportion_ci(int(np.sum(tp_at_h)), n_simulations),
                "sl_probability": _proportion_ci(int(np.sum(sl_at_h)), n_simulations),
                "expected_return": _mean_ci(net),
            },
            "expected_return": float(np.mean(net)),
            "median_return": float(np.median(net)),
            "expected_shortfall_95": float(np.mean(tail)) if tail.size else None,
            "return_percentiles": {str(q): float(np.percentile(net, q)) for q in (1, 5, 25, 50, 75, 95, 99)},
            "return_distribution": _histogram(net),
            "max_drawdown_percentiles": {str(q): float(np.percentile(drawdowns, q)) for q in (50, 90, 95, 99)},
        })

    flow_summary = summarize_order_flow_evidence(order_flow, ohlcv=ohlcv)
    bayes = bayesian_probability_update(
        base_tp_probability=horizon_results[0]["tp_probability"],
        historical_outcomes=historical_outcomes,
        current_volatility=float(np.std(sim_returns[-min(20, sim_returns.size):], ddof=1)) if sim_returns.size > 1 else None,
        regime=sim_meta.get("regime"),
        order_flow=flow_summary["evidence"],
    )
    out_of_sample = historical_out_of_sample_validation(
        sim_returns, target=target, stop=stop, direction=direction,
        entry_price=entry_price,
        horizon=horizons[0], cost_bps=cost_bps,
        holdout_returns=holdout_arr if holdout_arr is not None else None,
        simulated_tp_probability=horizon_results[0]["tp_probability"],
        simulated_sl_probability=horizon_results[0]["sl_probability"],
    ) if holdout_arr is not None else None

    sensitivity_report = None
    if sensitivity:
        sensitivity_report = _sensitivity(
            sim_returns, instrument=instrument, direction=direction, entry_price=entry_price,
            tp_pct=tp_pct, sl_pct=sl_pct, horizon=horizons[0], model=model,
            seed=seed, cost_bps=cost_bps, volatility_multiplier=volatility_multiplier,
            block_size=block_size,
        )

    fingerprint = hashlib.sha256(json.dumps({
        "instrument": instrument, "model": model, "seed": seed, "horizons": horizons,
        "n_simulations": n_simulations, "returns": sim_returns.tolist(),
    }, sort_keys=True).encode("utf-8")).hexdigest()
    simulation_id = f"mc-{MODEL_VERSION}-{fingerprint[:16]}"

    report = result_envelope("monte_carlo_trade_scenario", {
        "simulation_id": simulation_id,
        "model_version": MODEL_VERSION,
        "instrument": instrument,
        "direction": direction,
        "entry_price": entry_price,
        "tp_price": target,
        "sl_price": stop,
        "transaction_cost_bps": cost_bps,
        "simulation": {
            **sim_meta, "horizons": sorted(set(horizons)), "input_observations": int(sim_returns.size),
            "lookahead_guard": {
                "holdout_excluded_from_simulation": holdout_excluded,
                "holdout_observations": int(holdout_arr.size) if holdout_arr is not None else 0,
                "note": "Simulation parameters use in-sample returns only when a holdout is supplied.",
            },
        },
        "horizon_results": horizon_results,
        "bayesian_intelligence": bayes,
        "order_flow_integration": flow_summary,
        "out_of_sample_validation": out_of_sample,
        "sensitivity": sensitivity_report,
        "provenance": provenance or {"status": "CALLER_SUPPLIED_RETURNS", "classification": "SIMULATION_INPUT_NOT_MARKET_QUOTE"},
        "data_classification": "SIMULATED_SCENARIO_NOT_HISTORICAL_OBSERVATION",
        "assumptions": [
            "Simulated paths are model outputs, not observed market prices or forecasts.",
            "First-touch resolution uses close-to-close paths; intervals spanning both TP and SL are ambiguous, not guessed.",
            "No broker execution, market impact beyond linear cost_bps, borrow, financing or slippage model.",
            "Bayesian evidence is correlation-grouped to reduce double counting; likelihood ratios are bounded.",
        ],
        "boundary": "research_only_no_live_orders_no_guaranteed_returns",
    }, inputs={"instrument": instrument, "model": model, "n_simulations": n_simulations, "seed": seed,
               "horizons": horizons, "tp_pct": tp_pct, "sl_pct": sl_pct, "cost_bps": cost_bps})

    if audit:
        path = __import__("os").path.join(
            __import__("os").getenv("MARKET_MIND_DB", "./data"), "..", "mc_scenario_audit.jsonl"
        )
        append_record(__import__("pathlib").Path(path), {
            "event": "monte_carlo_scenario",
            "simulation_id": simulation_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "instrument": instrument,
            "model": model,
            "n_simulations": n_simulations,
            "seed": seed,
            "data_classification": report["data_classification"],
            "provider": (provenance or {}).get("provider_source"),
        })
        report["audit_event"] = "mc_scenario_audit.jsonl"
    return report


def bayesian_probability_update(
    *,
    base_tp_probability: float,
    historical_outcomes: dict[str, Any] | None = None,
    current_volatility: float | None = None,
    regime: str | None = None,
    order_flow: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Correlation-aware Bayesian update of base TP probability.

    Correlated signals are grouped (e.g. CVD + book imbalance -> order_flow)
    and combined once per group with bounded log-likelihood ratios.
    """
    prior = max(0.01, min(0.99, float(base_tp_probability)))
    hist = historical_outcomes or {}
    wins = hist.get("wins")
    total = hist.get("total")
    if isinstance(wins, (int, float)) and isinstance(total, (int, float)) and total > 0 and 0 <= wins <= total:
        prior = float((wins + 0.5) / (total + 1.0))
    evidence: list[dict[str, Any]] = []
    if current_volatility is not None and current_volatility > 0:
        evidence.append({"name": "current_volatility", "group": "volatility", "reliability": 0.5,
                         "likelihood_ratio": max(0.7, min(1.3, 1.0 - 0.1 * (current_volatility - 0.01) * 100))})
    if regime:
        evidence.append({"name": "regime", "group": "regime", "reliability": 0.5,
                         "likelihood_ratio": 0.9 if "high" in regime else 1.05})
    flow = order_flow or {}
    for key in ("footprint_delta", "cvd", "order_book_imbalance"):
        if key in flow and flow[key] is not None and not isinstance(flow[key], str):
            value = float(flow[key])
            evidence.append({"name": key, "group": "order_flow", "reliability": 0.6,
                             "likelihood_ratio": max(0.6, min(1.5, 1.0 + 0.3 * math.tanh(value)))})
    if flow.get("footprint_status") == "UNAVAILABLE" and not any(e["group"] == "order_flow" for e in evidence):
        evidence.append({"name": "order_flow_unavailable", "group": "order_flow", "reliability": 0.0, "likelihood_ratio": 1.0})
    for key in ("volume_ratio", "liquidity_depth", "heatmap_poc_distance_pct", "heatmap_value_area_width_pct", "poc_distance_pct"):
        if key in flow and flow[key] is not None:
            value = float(flow[key])
            scale = 10.0 if "pct" in key else 1.0
            evidence.append({"name": key, "group": "volume_liquidity", "reliability": 0.40,
                             "likelihood_ratio": max(0.7, min(1.4, 1.0 + 0.2 * math.tanh(value / scale)))})
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in evidence:
        groups.setdefault(item["group"], []).append(item)
    group_log_lr = {}
    for group, items in groups.items():
        # Correlated evidence within one group is averaged, not summed.
        weighted = sum(math.log(max(0.1, i["likelihood_ratio"])) * i["reliability"] for i in items)
        weight_sum = max(sum(i["reliability"] for i in items), 1e-9)
        group_log_lr[group] = max(-0.6, min(0.6, weighted / weight_sum))
    total_log_lr = max(-2.0, min(2.0, sum(group_log_lr.values())))
    prior_odds = prior / (1.0 - prior)
    posterior = (prior_odds * math.exp(total_log_lr)) / (1.0 + prior_odds * math.exp(total_log_lr))
    return {
        "prior_probability": prior,
        "posterior_probability": posterior,
        "delta": posterior - prior,
        "correlation_groups": {k: {"members": [i["name"] for i in v], "log_likelihood_ratio": group_log_lr[k]}
                               for k, v in groups.items()},
        "double_counting_guard": "correlated_signals_averaged_per_group_and_total_log_lr_bounded",
        "evidence_count": len(evidence),
        "limitations": ["Bayesian update is a research heuristic; priors and likelihood ratios are not calibrated to a live venue."],
    }


def historical_out_of_sample_validation(
    returns: Any, *, target: float, stop: float, direction: str,
    entry_price: float = 100.0,
    horizon: int, cost_bps: float = 5.0, holdout_returns: Any = None,
    simulated_tp_probability: float | None = None,
    simulated_sl_probability: float | None = None,
) -> dict[str, Any]:
    """Chronological out-of-sample first-touch comparison (no lookahead)."""
    r = as_1d_array(returns, "returns", min_length=10)
    holdout = as_1d_array(holdout_returns, "holdout_returns", min_length=5) if holdout_returns is not None else r[int(len(r) * 0.7):]
    if holdout.size < 5:
        raise ScenarioValidationError("insufficient out-of-sample observations")
    # Parameters come exclusively from `returns`; holdout starts from the
    # in-sample terminal price and is used only for realized outcome comparison.
    if not isinstance(entry_price, (int, float)) or entry_price <= 0:
        raise ScenarioValidationError("entry_price must be positive")
    in_sample_price = entry_price * float(np.prod(1.0 + r[:len(r) - len(holdout)]))
    # Scale TP/SL by the same relative percentage from the historical in-sample
    # terminal price (the holdout's actual starting level).
    scaled_target = in_sample_price * (target / entry_price)
    scaled_stop = in_sample_price * (stop / entry_price)
    full = np.concatenate([[in_sample_price], in_sample_price * np.cumprod(1.0 + holdout)])
    evaluated = full[:horizon + 1] if full.size > horizon + 1 else full
    _, outcome = _first_touch_steps(
        (evaluated / in_sample_price)[None, :], in_sample_price,
        scaled_target, scaled_stop, direction,
    )
    realized = {
        "tp_count": int(np.sum(outcome == 1)),
        "sl_count": int(np.sum(outcome == 2)),
        "ambiguous_count": int(np.sum(outcome == -1)),
        "total": int(evaluated.size - 1),
    }
    realized_tp = realized["tp_count"] / realized["total"]
    realized_sl = realized["sl_count"] / realized["total"]
    sample_adequate = realized["total"] >= 20 and (realized["tp_count"] + realized["sl_count"]) > 0
    calibration = None
    if simulated_tp_probability is not None and simulated_sl_probability is not None:
        calibration = {
            "simulated_tp_probability": simulated_tp_probability,
            "simulated_sl_probability": simulated_sl_probability,
            "tp_calibration_error": simulated_tp_probability - realized_tp,
            "sl_calibration_error": simulated_sl_probability - realized_sl,
            "sample_adequate": sample_adequate,
            "interpretation": (
                "Descriptive first-touch calibration on one chronological holdout; "
                "not proof of future predictive accuracy."
            ),
        }
    return {
        "chronological_split": "in_sample_parameters_only_holdout_used_for_evaluation",
        "lookahead_guard": True,
        "survivorship_note": "Only supplied chronological observations are evaluated; missing candles are not filled.",
        "evaluation_horizon": int(evaluated.size - 1),
        "realized": realized,
        "realized_tp_rate": realized_tp,
        "realized_sl_rate": realized_sl,
        "calibration": calibration,
        "limitations": ["Single historical holdout is a small sample; not proof of future calibration."],
    }


def _sensitivity(r: np.ndarray, **base: Any) -> dict[str, Any]:
    """Volatility and execution-cost sensitivity on a bounded scenario subset."""
    vol_rows = []
    for multiplier in (0.5, 1.0, 1.5, 2.0):
        paths, _ = simulate_paths(
            r, model=base["model"], n_simulations=1000, horizons=[base["horizon"]],
            seed=base["seed"], volatility_multiplier=multiplier,
            block_size=base["block_size"],
        )
        target = base["entry_price"] * (1.0 + base["tp_pct"] / 100.0 if base["direction"] == "long" else 1.0 - base["tp_pct"] / 100.0)
        stop = base["entry_price"] * (1.0 - base["sl_pct"] / 100.0 if base["direction"] == "long" else 1.0 + base["sl_pct"] / 100.0)
        _, outcome = _first_touch_steps(paths, base["entry_price"], target, stop, base["direction"])
        vol_rows.append({"volatility_multiplier": multiplier,
                         "tp_probability": float(np.mean(outcome == 1)),
                         "sl_probability": float(np.mean(outcome == 2))})
    cost_rows = []
    for bps in (0.0, base["cost_bps"], base["cost_bps"] * 2):
        cost = 2.0 * bps / 10_000.0
        sign = 1.0 if base["direction"] == "long" else -1.0
        paths, _ = simulate_paths(
            r, model=base["model"], n_simulations=1000, horizons=[base["horizon"]],
            seed=base["seed"], volatility_multiplier=base["volatility_multiplier"],
            block_size=base["block_size"],
        )
        terminal = paths[:, base["horizon"]]
        cost_rows.append({"cost_bps": bps, "expected_terminal_return": float(np.mean(sign * (terminal - 1.0) - cost))})
    return {"volatility": vol_rows, "execution_cost": cost_rows, "subset_scenarios": 1000}


def build_agent_scenario_report(worker_id: str, scenario: dict[str, Any]) -> dict[str, Any]:
    """Shared service interface exposing scenario intelligence to all 550 profiles."""
    if worker_id not in _WORKER_IDS:
        raise ScenarioValidationError("worker_id must identify a registered worker template")
    primary = scenario.get("horizon_results", [{}])[0]
    return {
        "worker_id": worker_id,
        "profile_count_registered": len(_WORKER_IDS),
        "execution_mode": "shared_deterministic_research_service",
        "autonomous_agent_execution_claimed": False,
        "simulation_id": scenario.get("simulation_id"),
        "instrument": scenario.get("instrument"),
        "scenario_count": scenario.get("simulation", {}).get("scenario_count"),
        "tp_probability": primary.get("tp_probability"),
        "sl_probability": primary.get("sl_probability"),
        "expected_return": primary.get("expected_return"),
        "risk_metrics": {
            "expected_shortfall_95": primary.get("expected_shortfall_95"),
            "max_drawdown_percentiles": primary.get("max_drawdown_percentiles"),
        },
        "confidence_intervals": primary.get("confidence_intervals_95"),
        "data_provenance": scenario.get("provenance"),
        "model_assumptions": scenario.get("assumptions"),
        "data_classification": scenario.get("data_classification"),
        "boundary": scenario.get("boundary"),
    }
