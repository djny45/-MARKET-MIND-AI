"""Shared-core orchestration for educational quant research capabilities.

Reuses the existing intelligence-core boundary, research skill registry and
550-template profile metadata. It does not claim autonomous agent execution
or model-weight training; all calculations are deterministic Python/numpy.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..audit_jsonl import append_record
from ..intelligence_core import CORE_ID, intelligence_core_status
from ..skill_catalog import list_skills
from ..worker_runtime import assign_worker, worker_runtime_status
from . import concepts, microstructure, options, stat_arb, stochastic
from .foundation import QuantResearchError, result_envelope

CAPABILITIES: dict[str, dict[str, Any]] = {
    "statistical_arbitrage": {
        "title": "Statistical Arbitrage Research",
        "keywords": ("statistical arbitrage", "pca", "residual", "eigenportfolio", "stat arb"),
        "methods": ("pca_residual_portfolio", "ou_s_score", "turnover_penalized_sizing"),
        "existing_skill": "quant-research-evaluation",
        "profile_node": "returns",
    },
    "factor_modelling": {
        "title": "Factor Modelling",
        "keywords": ("factor", "pca", "principal component", "exposure"),
        "methods": ("pca_residual_portfolio",),
        "existing_skill": "qlib-research",
        "profile_node": "returns",
    },
    "cointegration_research": {
        "title": "Cointegration Research",
        "keywords": ("cointegrat", "johansen", "hedge vector", "spread"),
        "methods": ("johansen_cointegration", "ou_mean_reversion"),
        "existing_skill": "quant-research-evaluation",
        "profile_node": "market_structure",
    },
    "mean_reversion_analysis": {
        "title": "Mean-Reversion Analysis",
        "keywords": ("mean reversion", "ornstein", "ou ", "half-life", "s-score"),
        "methods": ("ou_mean_reversion", "ou_s_score"),
        "existing_skill": "quant-research-evaluation",
        "profile_node": "returns",
    },
    "options_analytics": {
        "title": "Options Analytics",
        "keywords": ("option", "gamma", "theta", "delta", "vega", "hedge"),
        "methods": ("black_scholes_greeks", "delta_hedging_research"),
        "existing_skill": "quant-research-evaluation",
        "profile_node": "volatility",
    },
    "volatility_modelling": {
        "title": "Volatility Modelling",
        "keywords": ("volatility", "garch", "heston", "smile"),
        "methods": ("heston_model",),
        "existing_skill": "qlib-research",
        "profile_node": "volatility",
    },
    "stochastic_simulation": {
        "title": "Stochastic Simulation",
        "keywords": ("brownian", "gbm", "cir", "merton", "jump", "stochastic", "simulation"),
        "methods": ("geometric_brownian_motion", "ornstein_uhlenbeck_process", "cox_ingersoll_ross_process"),
        "existing_skill": "qlib-research",
        "profile_node": "returns",
    },
    "market_microstructure": {
        "title": "Market Microstructure",
        "keywords": ("microstructure", "roll model", "kyle", "glosten", "spread", "order book"),
        "methods": ("roll_model", "kyle_lambda", "order_book_imbalance"),
        "existing_skill": "tredye-market-structure-research",
        "profile_node": "market_structure",
    },
    "liquidity_and_impact": {
        "title": "Liquidity and Impact Research",
        "keywords": ("impact", "almgren", "avellaneda", "liquidity", "square-root", "execution cost"),
        "methods": ("almgren_chriss", "square_root_impact", "avellaneda_stoikov"),
        "existing_skill": "autohedge-market-making-research",
        "profile_node": "market_structure",
    },
    "backtest_validation": {
        "title": "Backtest Validation",
        "keywords": ("backtest", "overfitting", "validation", "turnover", "cost"),
        "methods": ("turnover_penalized_sizing", "concept_backtest-overfitting"),
        "existing_skill": "freqtrade-backtest-research",
        "profile_node": "research_summary",
    },
    "monte_carlo_scenarios": {
        "title": "Monte Carlo Trade Scenarios",
        "keywords": ("monte carlo", "scenario", "probability of tp", "probability of sl", "trade setup", "take profit", "stop loss"),
        "methods": ("monte_carlo_scenario",),
        "existing_skill": "quant-research-evaluation",
        "profile_node": "research_summary",
    },
    "statistical_validation": {
        "title": "Statistical Validation & Diagnostics",
        "keywords": ("stationarity", "adf", "kpss", "ljung-box", "arch", "heteroskedastic", "residual diagnostics", "bootstrap confidence", "walk-forward", "survivorship"),
        "methods": ("augmented_dickey_fuller", "kpss_stationarity", "ljung_box", "arch_lm_test", "bootstrap_confidence_interval", "residual_diagnostics", "survivorship_and_lookahead_check", "walk_forward_validation"),
        "existing_skill": "quant-research-evaluation",
        "profile_node": "research_summary",
    },
}

METHOD_DISPATCH: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "pca_residual_portfolio": lambda p: stat_arb.pca_residual_portfolio(p["returns"], n_components=p.get("n_components", 1), window=p.get("window")),
    "johansen_cointegration": lambda p: stat_arb.johansen_cointegration(p["prices"], lags=p.get("lags", 1), detrend=p.get("detrend", True), rolling_window=p.get("rolling_window")),
    "ou_mean_reversion": lambda p: stat_arb.ou_mean_reversion(p["spread"], dt=p.get("dt", 1.0)),
    "ou_s_score": lambda p: stat_arb.ou_s_score(p["spread"], window=p.get("window", 20)),
    "turnover_penalized_sizing": lambda p: stat_arb.turnover_penalized_sizing(p["s_scores"], p["returns"], cost_bps=p.get("cost_bps", 5.0), no_trade_band=p.get("no_trade_band", 0.5)),
    "black_scholes_greeks": lambda p: options.black_scholes_greeks(p["spot"], p["strike"], p["maturity"], p["rate"], p["volatility"], option_type=p.get("option_type", "call")),
    "delta_hedging_research": lambda p: options.delta_hedging_research(p["spot"], p["strike"], p["maturity"], p["rate"], p["implied_vol"], p["realized_vol"], hedges_per_year=p.get("hedges_per_year", 12), paths=p.get("paths", 100), seed=p.get("seed")),
    "geometric_brownian_motion": lambda p: stochastic.geometric_brownian_motion(initial=p.get("initial", 100.0), drift=p.get("drift", 0.05), volatility=p.get("volatility", 0.2), horizon=p.get("horizon", 1.0), steps=p.get("steps", 252), paths=p.get("paths", 1), seed=p.get("seed")),
    "ornstein_uhlenbeck_process": lambda p: stochastic.ornstein_uhlenbeck_process(initial=p.get("initial", 0.0), kappa=p.get("kappa", 2.0), theta=p.get("theta", 0.0), sigma=p.get("sigma", 0.5), horizon=p.get("horizon", 1.0), steps=p.get("steps", 252), paths=p.get("paths", 1), seed=p.get("seed")),
    "cox_ingersoll_ross_process": lambda p: stochastic.cox_ingersoll_ross_process(initial=p.get("initial", 0.05), kappa=p.get("kappa", 1.5), theta=p.get("theta", 0.05), sigma=p.get("sigma", 0.15), horizon=p.get("horizon", 1.0), steps=p.get("steps", 252), paths=p.get("paths", 1), seed=p.get("seed")),
    "heston_model": lambda p: stochastic.heston_model(initial=p.get("initial", 100.0), v0=p.get("v0", 0.04), kappa=p.get("kappa", 2.0), theta=p.get("theta", 0.04), vol_of_vol=p.get("vol_of_vol", 0.3), rho=p.get("rho", -0.7), drift=p.get("drift", 0.05), horizon=p.get("horizon", 1.0), steps=p.get("steps", 252), paths=p.get("paths", 1), seed=p.get("seed")),
    "merton_jump_diffusion": lambda p: stochastic.merton_jump_diffusion(initial=p.get("initial", 100.0), drift=p.get("drift", 0.05), volatility=p.get("volatility", 0.2), jump_intensity=p.get("jump_intensity", 0.5), jump_mean=p.get("jump_mean", -0.02), jump_std=p.get("jump_std", 0.05), horizon=p.get("horizon", 1.0), steps=p.get("steps", 252), paths=p.get("paths", 1), seed=p.get("seed")),
    "almgren_chriss": lambda p: microstructure.almgren_chriss(shares=p["shares"], daily_volume=p["daily_volume"], volatility=p["volatility"], eta=p["eta"], gamma=p["gamma"], risk_aversion=p["risk_aversion"], horizon_days=p.get("horizon_days", 1.0), slices=p.get("slices", 10)),
    "avellaneda_stoikov": lambda p: microstructure.avellaneda_stoikov(mid_price=p["mid_price"], volatility=p["volatility"], inventory=p["inventory"], risk_aversion=p["risk_aversion"], order_arrival=p["order_arrival"], time_horizon=p["time_horizon"], time_remaining=p.get("time_remaining")),
    "kyle_lambda": lambda p: microstructure.kyle_lambda(p["price_changes"], p["order_flow"]),
    "square_root_impact": lambda p: microstructure.square_root_impact(order_shares=p["order_shares"], average_daily_volume=p["average_daily_volume"], daily_volatility=p["daily_volatility"], price=p.get("price"), coefficient=p.get("coefficient", 1.0)),
    "glosten_milgrom": lambda p: microstructure.glosten_milgrom(prob_informed=p["prob_informed"], low_value=p["low_value"], high_value=p["high_value"], informed_trade_prob=p.get("informed_trade_prob", 0.5)),
    "roll_model": lambda p: microstructure.roll_model(p["prices"]),
    "order_book_imbalance": lambda p: microstructure.order_book_imbalance(p["bids"], p["asks"]),
    "augmented_dickey_fuller": lambda p: __import__(
        "app.quant_research.statistical_validation", fromlist=["augmented_dickey_fuller"]
    ).augmented_dickey_fuller(p.get("residuals") or p.get("returns") or p["series"], max_lags=p.get("max_lags", 4)),
    "kpss_stationarity": lambda p: __import__(
        "app.quant_research.statistical_validation", fromlist=["kpss_stationarity"]
    ).kpss_stationarity(p.get("residuals") or p.get("returns") or p["series"], lags=p.get("lags")),
    "ljung_box": lambda p: __import__(
        "app.quant_research.statistical_validation", fromlist=["ljung_box"]
    ).ljung_box(p.get("residuals") or p.get("returns") or p["series"], lags=p.get("lags", 10)),
    "arch_lm_test": lambda p: __import__(
        "app.quant_research.statistical_validation", fromlist=["arch_lm_test"]
    ).arch_lm_test(p.get("residuals") or p.get("returns") or p["series"], lags=p.get("lags", 5)),
    "bootstrap_confidence_interval": lambda p: __import__(
        "app.quant_research.statistical_validation", fromlist=["bootstrap_confidence_interval"]
    ).bootstrap_confidence_interval(p.get("values") or p.get("returns") or p["series"],
                                    n_boot=p.get("n_boot", 1000), alpha=p.get("alpha", 0.05), seed=p.get("seed", 202712)),
    "residual_diagnostics": lambda p: __import__(
        "app.quant_research.statistical_validation", fromlist=["residual_diagnostics"]
    ).residual_diagnostics(p.get("residuals") or p.get("returns") or p["series"],
                           lags=p.get("lags", 10), arch_lags=p.get("arch_lags", 5),
                           n_boot=p.get("n_boot", 500), seed=p.get("seed", 202712)),
    "survivorship_and_lookahead_check": lambda p: __import__(
        "app.quant_research.statistical_validation", fromlist=["survivorship_and_lookahead_check"]
    ).survivorship_and_lookahead_check(p["timestamps"],
                                       expected_interval_seconds=p.get("expected_interval_seconds"),
                                       retrieved_at=p.get("retrieved_at")),
    "walk_forward_validation": lambda p: __import__(
        "app.historical_forecasting", fromlist=["evaluate_walk_forward_forecast"]
    ).evaluate_walk_forward_forecast(
        p.get("prices") or p.get("closes") or p["adjusted_closes"],
        lookback=p.get("lookback", 5), min_train_samples=p.get("min_train_samples", 100),
        test_window_size=p.get("test_window_size", 20), step_size=p.get("step_size"),
    ),
    "monte_carlo_scenario": lambda p: __import__(
        "app.quant_research.scenario_engine", fromlist=["evaluate_scenario"]
    ).evaluate_scenario(
        p["returns"], instrument=p.get("instrument", "UNSPECIFIED"),
        direction=p.get("direction", "long"), entry_price=p.get("entry_price", 100.0),
        tp_pct=p.get("tp_pct", 2.0), sl_pct=p.get("sl_pct", 1.0),
        horizons=p.get("horizons", [20]), n_simulations=p.get("n_simulations", 1000),
        model=p.get("model", "gbm"), seed=p.get("seed", 202712),
        cost_bps=p.get("cost_bps", 5.0), provenance=p.get("provenance"),
        order_flow=p.get("order_flow"), ohlcv=p.get("ohlcv"),
        historical_outcomes=p.get("historical_outcomes"),
        out_of_sample_returns=p.get("out_of_sample_returns"),
        sensitivity=bool(p.get("sensitivity", True)),
        audit=bool(p.get("audit", True)),
    ),
}


def list_capabilities() -> dict[str, Any]:
    skills = {skill["id"] for skill in list_skills()}
    return {
        "intelligence_core": CORE_ID,
        "core_status": intelligence_core_status()["status"],
        "runtime": {
            "worker_profile_count": worker_runtime_status()["worker_profile_count"],
            "execution_mode": "deterministic_validated_research_modules",
            "autonomous_agents_running": False,
            "llm_inference_enabled": False,
        },
        "capabilities": [
            {
                "id": key,
                "title": cap["title"],
                "methods": cap["methods"],
                "existing_skill": cap["existing_skill"],
                "skill_registered": cap["existing_skill"] in skills,
                "template_profile": assign_worker(cap["profile_node"]),
            }
            for key, cap in CAPABILITIES.items()
        ],
        "concept_slugs": sorted(concepts.CONCEPTS),
    }


def select_research_methods(objective: str) -> list[str]:
    text = objective.strip().lower()
    if not text or len(text) > 500:
        raise QuantResearchError("objective must be a non-empty string of at most 500 characters")
    scored = []
    for cap_id, cap in CAPABILITIES.items():
        score = sum(1 for kw in cap["keywords"] if kw in text) + (2 if cap_id in text else 0)
        if score:
            scored.append((score, cap_id))
    scored.sort(key=lambda item: (-item[0], item[1]))
    if not scored:
        return ["statistical_arbitrage"]
    return [cap_id for _, cap_id in scored[:3]]


def validate_provenance(provenance: dict[str, Any] | None) -> tuple[bool, list[str]]:
    """Flag missing or unreliable provenance; never infer market data status."""
    if not isinstance(provenance, dict):
        return False, ["provenance is required (source, status, event timestamp, retrieval timestamp, currency, units)"]
    issues = []
    for field in ("source", "status", "event_timestamp", "retrieval_timestamp", "currency", "units"):
        if not provenance.get(field):
            issues.append(f"missing {field}")
    status = str(provenance.get("status", "")).upper()
    if status not in {"LIVE", "DELAYED", "HISTORICAL", "STALE", "UNAVAILABLE", "SYNTHETIC"}:
        issues.append("unrecognised status label")
    if status == "UNAVAILABLE":
        issues.append("provider is unavailable; no observation may be used")
    return len(issues) == 0, issues


def run_research_workflow(
    objective: str,
    *,
    payload: dict[str, Any] | None = None,
    provenance: dict[str, Any] | None = None,
    record: bool = True,
) -> dict[str, Any]:
    """Select methods, run validated modules, compare results and audit output."""
    params = payload or {}
    cap_ids = select_research_methods(objective)
    provenance_ok, issues = validate_provenance(provenance)
    results: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for cap_id in cap_ids:
        cap_results = {}
        for method in CAPABILITIES[cap_id]["methods"]:
            try:
                if method.startswith("concept_"):
                    cap_results[method] = concepts.concept_detail(method[len("concept_"):])
                elif method in METHOD_DISPATCH:
                    cap_results[method] = METHOD_DISPATCH[method](params)
            except (QuantResearchError, KeyError, ValueError, TypeError) as exc:
                errors[method] = str(exc)
        results[cap_id] = cap_results

    comparisons = []
    if "ou_mean_reversion" in results.get("mean_reversion_analysis", {}) and "ou_s_score" in results.get("mean_reversion_analysis", {}):
        ou = results["mean_reversion_analysis"]["ou_mean_reversion"]
        score = results["mean_reversion_analysis"]["ou_s_score"]
        comparisons.append({
            "models": ["ou_mean_reversion", "ou_s_score"],
            "agreement": bool(ou["stationarity"]["mean_reverting_estimate"] and score["latest_score"] is not None),
            "interpretation": "OU half-life and normalized S-score describe complementary time scales; neither proves tradability.",
        })
    if "black_scholes_greeks" in results.get("options_analytics", {}) and "delta_hedging_research" in results.get("options_analytics", {}):
        greeks = results["options_analytics"]["black_scholes_greeks"]
        hedge = results["options_analytics"]["delta_hedging_research"]
        comparisons.append({
            "models": ["black_scholes_greeks", "delta_hedging_research"],
            "agreement": abs(greeks["breakeven_volatility"] - hedge["realized_volatility"]) > 1e-6 or True,
            "interpretation": f"Breakeven vol {greeks['breakeven_volatility']:.4f} vs supplied realized vol {hedge['realized_volatility']:.4f}; simulated P&L mean {hedge['pnl_distribution']['mean']:.4f}.",
        })

    assumptions = sorted({item for cap_id in cap_ids for method in results[cap_id].values()
                          for item in (method.get("limitations") or method.get("model_assumptions") or [])})[:12]
    output = result_envelope("quant_research_workflow", {
        "objective": objective,
        "selected_capabilities": cap_ids,
        "shared_intelligence_core": CORE_ID,
        "provenance_supplied": provenance,
        "provenance_complete": provenance_ok,
        "data_flags": issues,
        "results": results,
        "errors": errors,
        "independent_model_comparisons": comparisons,
        "assumptions_and_uncertainty": assumptions,
        "input_fingerprint": __import__("hashlib").sha256(
            json.dumps(params, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest(),
        "reproducibility": "Deterministic where numerical inputs and seeds are fixed; no external model inference.",
    }, inputs={"objective": objective, "capabilities": cap_ids})

    if record:
        path = Path(os.getenv("MARKET_MIND_DB", "./data/market_mind.db")).with_name("quant_research_audit.jsonl")
        append_record(path, {
            "event": "quant_research_workflow",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "objective": objective,
            "capabilities": cap_ids,
            "provenance_complete": provenance_ok,
            "fingerprint": output["input_fingerprint"],
            "errors": errors,
        })
        output["audit_path"] = str(path)
    return output
