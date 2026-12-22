"""12 core quantitative concepts: interactive, computed educational library.

Every worked example is computed deterministically here. Examples use
illustrative inputs, never presented as observed market data.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .foundation import QuantResearchError, result_envelope
from .options import black_scholes_greeks
from .stochastic import geometric_brownian_motion

CONCEPTS: dict[str, dict[str, Any]] = {
    "no-arbitrage-pricing": {
        "title": "No-Arbitrage Pricing",
        "formula": "V_0 = E^Q[e^{-rT} payoff] ; discounted price is a Q-martingale",
        "plain_language": "A replicable claim must match the cost of replicating it, or a riskless profit exists.",
        "assumptions": ["Frictionless markets", "No arbitrage", "Known short rate or risk-neutral measure"],
        "inputs": {"payoff": "terminal cash flow", "rate": "continuous risk-free rate", "maturity": "years"},
        "limitations": ["Ignores financing spreads, borrow costs, margins and counterparty risk."],
        "common_mistakes": ["Using real-world drift instead of risk-neutral drift for derivative pricing."],
    },
    "black-scholes": {
        "title": "Black-Scholes",
        "formula": "C = S N(d1) - K e^{-rT} N(d2), d1 = [ln(S/K)+(r+σ²/2)T]/(σ√T)",
        "plain_language": "European option value under constant volatility and continuous hedging.",
        "assumptions": ["European exercise", "Constant σ and r", "Log-normal spot", "No dividends/costs"],
        "inputs": {"spot": "S", "strike": "K", "maturity": "T", "rate": "r", "volatility": "σ"},
        "limitations": ["Smiles, jumps and discrete hedging cause real deviations."],
        "common_mistakes": ["Treating model price as an executable market quote."],
    },
    "the-greeks": {
        "title": "The Greeks",
        "formula": "Δ=∂V/∂S, Γ=∂²V/∂S², Θ=∂V/∂t, ν=∂V/∂σ",
        "plain_language": "Local sensitivities of an option value to spot, curvature, time and volatility.",
        "assumptions": ["Differentiable pricing model (Black-Scholes in the worked example)"],
        "inputs": {"spot": "S", "strike": "K", "maturity": "T", "rate": "r", "volatility": "σ"},
        "limitations": ["Sensitivities are local and change with spot/time/vol."],
        "common_mistakes": ["Confusing per-day theta with per-year theta or vega per 1% with per 100%."],
    },
    "put-call-parity": {
        "title": "Put-Call Parity",
        "formula": "C - P = S - K e^{-rT}",
        "plain_language": "A long call plus a short put must equal a forward purchase of the underlying.",
        "assumptions": ["European options", "Same strike/maturity", "No dividends or yields"],
        "inputs": {"call": "C", "put": "P", "spot": "S", "strike": "K", "rate": "r", "maturity": "T"},
        "limitations": ["Dividends, borrow costs and early exercise break the simple identity."],
        "common_mistakes": ["Applying parity to American options without early-exercise adjustments."],
    },
    "implied-volatility-smile": {
        "title": "Implied Volatility Smile",
        "formula": "σ_impl(K) = invert_{σ}[BS_price(S,K,T,r,σ) = market_price(K)]",
        "plain_language": "Option-implied volatility varies with strike, revealing non-lognormal tails.",
        "assumptions": ["A pricing model is chosen for inversion", "Quotes are synchronous and reliable"],
        "inputs": {"spot": "S", "maturity": "T", "rate": "r", "market_prices": "by strike"},
        "limitations": ["Illustrative parabola here; real smiles are fitted to observed quotes."],
        "common_mistakes": ["Interpreting a fitted smile as observed market data."],
    },
    "garch-volatility": {
        "title": "GARCH and Volatility Modelling",
        "formula": "σ_t² = ω + α ε_{t-1}² + β σ_{t-1}² ; α + β < 1",
        "plain_language": "Today's variance depends on past shocks and past variance, creating volatility clustering.",
        "assumptions": ["Stationary parameters", "Mean-zero innovations"],
        "inputs": {"omega": "ω", "alpha": "α", "beta": "β", "returns": "series"},
        "limitations": ["Symmetric GARCH does not capture leverage effects without extensions."],
        "common_mistakes": ["Ignoring the stationarity constraint α + β < 1."],
    },
    "efficient-frontier": {
        "title": "Efficient Frontier",
        "formula": "min w'Σw s.t. w'μ = target, w'1 = 1",
        "plain_language": "Portfolios that offer the lowest variance for a given expected return.",
        "assumptions": ["Known μ and Σ", "Single-period mean-variance preferences"],
        "inputs": {"expected_returns": "μ", "covariance": "Σ"},
        "limitations": ["Highly sensitive to estimated inputs; estimation error dominates."],
        "common_mistakes": ["Treating historical sample means as forward expected returns."],
    },
    "mean-variance-optimization": {
        "title": "Mean-Variance Optimization",
        "formula": "max w'μ - (λ/2) w'Σw s.t. w'1 = 1",
        "plain_language": "Trade expected return against variance using a risk-aversion parameter.",
        "assumptions": ["Quadratic utility or mean-variance objective"],
        "inputs": {"expected_returns": "μ", "covariance": "Σ", "risk_aversion": "λ"},
        "limitations": ["Unconstrained solutions can take large short positions."],
        "common_mistakes": ["Optimizing without turnover, weight or leverage constraints."],
    },
    "capm-beta": {
        "title": "CAPM and Beta",
        "formula": "E[R_i] = R_f + β_i (E[R_m] - R_f), β_i = Cov(R_i,R_m)/Var(R_m)",
        "plain_language": "Systematic market exposure drives the expected excess return of an asset.",
        "assumptions": ["Single market factor", "Frictionless diversification"],
        "inputs": {"asset_returns": "R_i", "market_returns": "R_m", "risk_free": "R_f"},
        "limitations": ["Empirical alphas and size/value factors violate single-factor CAPM."],
        "common_mistakes": ["Confusing beta with correlation."],
    },
    "kelly-criterion": {
        "title": "Kelly Criterion",
        "formula": "f* = (p b - q) / b ; fractional Kelly = c f*, 0 < c ≤ 1",
        "plain_language": "Long-run geometric-growth-optimal fraction for a binary bet with payoff b.",
        "assumptions": ["Known stable p and b", "Independent repeated bets"],
        "inputs": {"win_prob": "p", "payoff_ratio": "b", "fraction": "c"},
        "limitations": ["Full Kelly is volatile; parameter uncertainty argues for fractional sizing."],
        "common_mistakes": ["Using estimated edge without uncertainty haircuts."],
    },
    "var-expected-shortfall": {
        "title": "Value at Risk and Expected Shortfall",
        "formula": "VaR_α = -Q_α(L); ES_α = -E[L | L ≥ -VaR_α]",
        "plain_language": "VaR is a loss quantile; ES averages losses beyond that quantile.",
        "assumptions": ["Loss distribution estimated from a model or historical sample"],
        "inputs": {"returns": "sample", "confidence": "α"},
        "limitations": ["VaR ignores tail shape; both are sensitive to estimation window."],
        "common_mistakes": ["Summing VaR across positions without dependence modelling."],
    },
    "backtest-overfitting": {
        "title": "Backtest Overfitting",
        "formula": "Degradation = OOS_metric - IS_metric; track trial count N and deflated Sharpe",
        "plain_language": "Searching many strategies inflates in-sample performance by selecting noise.",
        "assumptions": ["Finite trial count", "Chronological out-of-sample split"],
        "inputs": {"in_sample": "metrics", "out_of_sample": "metrics", "trials": "N"},
        "limitations": ["Textbook trial-count adjustment is approximate; multiple testing is subtle."],
        "common_mistakes": ["Tuning on the holdout set or ignoring transaction costs."],
    },
}


def _worked_example(slug: str) -> dict[str, Any]:
    s, k, t, r, vol = 100.0, 100.0, 1.0, 0.03, 0.20
    if slug == "no-arbitrage-pricing":
        df = math.exp(-r * t)
        return {"inputs": {"payoff": 110.0, "rate": r, "maturity": t}, "discount_factor": df,
                "present_value": 110.0 * df, "replication_note": "A certain 110 payoff discounted at 3% for 1 year."}
    if slug in ("black-scholes", "the-greeks"):
        g = black_scholes_greeks(s, k, t, r, vol, option_type="call")
        return {"inputs": {"spot": s, "strike": k, "maturity": t, "rate": r, "volatility": vol},
                "price": g["price"], "delta": g["delta"], "gamma": g["gamma"],
                "theta_per_day": g["theta_per_day"], "vega_per_1_vol": g["vega_per_1_vol"],
                "chart": [{"spot": price, "delta": black_scholes_greeks(price, k, t, r, vol)["delta"],
                           "price": black_scholes_greeks(price, k, t, r, vol)["price"]}
                          for price in range(70, 131, 5)]}
    if slug == "put-call-parity":
        call = black_scholes_greeks(s, k, t, r, vol, option_type="call")["price"]
        put = black_scholes_greeks(s, k, t, r, vol, option_type="put")["price"]
        return {"inputs": {"spot": s, "strike": k, "rate": r, "maturity": t},
                "call": call, "put": put, "call_minus_put": call - put,
                "forward": s - k * math.exp(-r * t), "parity_residual": (call - put) - (s - k * math.exp(-r * t))}
    if slug == "implied-volatility-smile":
        strikes = [90, 95, 100, 105, 110]
        return {"inputs": {"spot": s, "maturity": t, "rate": r},
                "illustrative_smile": [{"strike": strike, "implied_vol": vol + 0.0003 * (strike - 100) ** 2}
                                       for strike in strikes],
                "note": "Parabolic illustrative curve, NOT observed market quotes."}
    if slug == "garch-volatility":
        omega, alpha, beta = 0.00001, 0.12, 0.80
        rng = np.random.default_rng(202712)
        eps = rng.normal(0.0, 0.01, 60)
        var = np.zeros(len(eps)); var[0] = omega / (1 - alpha - beta)
        for i in range(1, len(eps)):
            var[i] = omega + alpha * eps[i - 1] ** 2 + beta * var[i - 1]
        return {"inputs": {"omega": omega, "alpha": alpha, "beta": beta},
                "persistence": alpha + beta,
                "variance_path": np.sqrt(var).tolist(),
                "note": "Deterministic simulated illustration, not observed volatility."}
    if slug in ("efficient-frontier", "mean-variance-optimization"):
        mu = np.array([0.06, 0.10, 0.08])
        cov = np.array([[0.04, 0.008, 0.004], [0.008, 0.09, 0.012], [0.004, 0.012, 0.06]])
        ones = np.ones(3)
        inv_cov = np.linalg.inv(cov)
        ones_inv = inv_cov @ ones
        w_mvp = ones_inv / float(ones @ ones_inv)
        lam = 3.0
        raw = inv_cov @ mu / lam
        w_opt = raw - ones_inv * ((float(ones @ raw) - 1.0) / float(ones @ ones_inv))
        frontier = []
        a = float(mu @ inv_cov @ mu)
        b = float(mu @ inv_cov @ ones)
        c = float(ones @ inv_cov @ ones)
        denom = a * c - b * b
        for target in np.linspace(0.065, 0.095, 7):
            w = inv_cov @ ((c * target - b) * mu + (a - b * target) * ones) / denom
            frontier.append({"return": float(target), "volatility": float(math.sqrt(w @ cov @ w))})
        return {"inputs": {"expected_returns": mu.tolist(), "covariance": cov.tolist(), "risk_aversion": lam},
                "min_variance_weights": w_mvp.tolist(), "mean_variance_weights": w_opt.tolist(),
                "frontier": frontier, "note": "Illustrative covariance and expected returns."}
    if slug == "capm-beta":
        rng = np.random.default_rng(202712)
        market = rng.normal(0.0004, 0.01, 120)
        beta = 1.25
        asset = 0.0001 + beta * market + rng.normal(0.0, 0.005, 120)
        est_beta = float(np.cov(asset, market, ddof=1)[0, 1] / np.var(market, ddof=1))
        return {"inputs": {"risk_free": 0.02, "market_premium": 0.05, "true_beta": beta},
                "estimated_beta": est_beta, "capm_expected_return": 0.02 + est_beta * 0.05,
                "chart": [{"market": float(m), "asset": float(a)} for m, a in list(zip(market, asset))[:40]],
                "note": "Simulated returns for teaching; not market observations."}
    if slug == "kelly-criterion":
        p, b, c = 0.55, 1.0, 0.5
        full = (p * b - (1 - p)) / b
        return {"inputs": {"win_prob": p, "payoff_ratio": b, "fraction": c},
                "full_kelly": full, "fractional_kelly": c * full,
                "sensitivity": [{"fraction": f, "size": f * full} for f in (0.25, 0.5, 0.75, 1.0)]}
    if slug == "var-expected-shortfall":
        rng = np.random.default_rng(202712)
        returns = rng.normal(0.0003, 0.012, 500)
        alpha = 0.95
        var = float(-np.percentile(returns, (1 - alpha) * 100))
        tail = returns[returns <= -var]
        return {"inputs": {"confidence": alpha, "observations": len(returns)},
                "var": var, "expected_shortfall": float(-np.mean(tail)) if tail.size else None,
                "histogram": np.histogram(returns, bins=15)[0].tolist(),
                "note": "Simulated return sample; not observed portfolio losses."}
    if slug == "backtest-overfitting":
        trials = 50
        is_best, oos_metric = 0.18, 0.03
        expected_max_noise = 0.04 * math.sqrt(2 * math.log(trials))
        return {"inputs": {"trials": trials, "in_sample_best": is_best, "out_of_sample": oos_metric},
                "degradation": oos_metric - is_best,
                "approximate_expected_selection_bias_at_sigma_0_04": expected_max_noise,
                "note": "Illustrative trial-count bias, not a formal deflated Sharpe estimate."}
    raise QuantResearchError(f"unknown concept: {slug}")


def list_concepts() -> list[dict[str, Any]]:
    return [{"slug": slug, **{k: v for k, v in item.items() if k not in ("inputs",)}}
            for slug, item in CONCEPTS.items()]


def concept_detail(slug: str) -> dict[str, Any]:
    if slug not in CONCEPTS:
        raise QuantResearchError("unknown quant concept")
    return result_envelope("quant_concept", {
        "slug": slug,
        **CONCEPTS[slug],
        "worked_example": _worked_example(slug),
        "data_status": "ILLUSTRATIVE_DETERMINISTIC_EXAMPLE_NOT_MARKET_DATA",
    }, inputs={"concept": slug})
