"""Educational Black-Scholes and delta-hedging analytics (research only).

Theoretical model outputs are clearly separated from any observed market
input. Nothing in this module places, hedges or routes an order.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .foundation import QuantResearchError, as_1d_array, result_envelope


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _is_finite_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def black_scholes_greeks(
    spot: float,
    strike: float,
    maturity: float,
    rate: float,
    volatility: float,
    *,
    option_type: str = "call",
) -> dict[str, Any]:
    """Black-Scholes price and delta/gamma/theta/vega (per year, no dividends)."""
    for name, value in (("spot", spot), ("strike", strike), ("volatility", volatility)):
        if not _is_finite_number(value) or value <= 0:
            raise QuantResearchError(f"{name} must be a positive finite number")
    if not _is_finite_number(maturity) or maturity <= 0:
        raise QuantResearchError("maturity must be positive (years)")
    if not _is_finite_number(rate) or abs(rate) > 2:
        raise QuantResearchError("rate must be finite and within [-2, 2]")
    if option_type not in ("call", "put"):
        raise QuantResearchError("option_type must be call or put")

    sqrt_t = math.sqrt(maturity)
    d1 = (math.log(spot / strike) + (rate + 0.5 * volatility ** 2) * maturity) / (volatility * sqrt_t)
    d2 = d1 - volatility * sqrt_t
    discount = math.exp(-rate * maturity)
    gamma = _norm_pdf(d1) / (spot * volatility * sqrt_t)
    vega = spot * _norm_pdf(d1) * sqrt_t  # per 1.0 (100 vol points)
    if option_type == "call":
        price = spot * _norm_cdf(d1) - strike * discount * _norm_cdf(d2)
        delta = _norm_cdf(d1)
        theta = (-spot * _norm_pdf(d1) * volatility / (2 * sqrt_t)
                 - rate * strike * discount * _norm_cdf(d2)) / 365.0  # per calendar day
    else:
        price = strike * discount * _norm_cdf(-d2) - spot * _norm_cdf(-d1)
        delta = _norm_cdf(d1) - 1.0
        theta = (-spot * _norm_pdf(d1) * volatility / (2 * sqrt_t)
                 + rate * strike * discount * _norm_cdf(-d2)) / 365.0
    dollar_gamma = 0.5 * gamma * spot ** 2
    # Gamma-theta identity (per year): theta_yr + 0.5 * vol^2 * S^2 * gamma = r * (V - S * delta)
    theta_year = theta * 365.0
    identity_residual = theta_year + dollar_gamma * volatility ** 2 - rate * (price - spot * delta)
    breakeven_vol = math.sqrt(max(0.0, -2.0 * theta_year / (spot ** 2 * gamma))) if gamma > 0 else None
    return result_envelope(
        "black_scholes_greeks",
        {
            "option_type": option_type,
            "price": price,
            "delta": delta,
            "gamma": gamma,
            "theta_per_day": theta,
            "vega_per_1_vol": vega,
            "dollar_gamma_per_1_vol_squared": dollar_gamma,
            "dollar_gamma_per_1_pct_move": dollar_gamma * 0.0001,
            "breakeven_volatility": breakeven_vol,
            "gamma_theta_identity_residual": identity_residual,
            "d1": d1,
            "d2": d2,
            "model_assumptions": [
                "Constant volatility and risk-free rate; European exercise; no dividends or transaction costs.",
                "Theoretical model output only; not an observed market quote or trading recommendation.",
            ],
        },
        inputs={"spot": spot, "strike": strike, "maturity": maturity, "rate": rate, "volatility": volatility, "option_type": option_type},
    )


def implied_volatility_from_price(
    price: float,
    spot: float,
    strike: float,
    maturity: float,
    rate: float,
    *,
    option_type: str = "call",
    tolerance: float = 1e-8,
    max_iterations: int = 100,
) -> dict[str, Any]:
    """Invert the Black-Scholes price for implied volatility by bisection."""
    if not _is_finite_number(price) or price <= 0:
        raise QuantResearchError("market price must be positive")
    for name, value in (("spot", spot), ("strike", strike), ("maturity", maturity)):
        if not _is_finite_number(value) or value <= 0:
            raise QuantResearchError(f"{name} must be a positive finite number")
    if not _is_finite_number(rate) or abs(rate) > 2:
        raise QuantResearchError("rate must be finite and within [-2, 2]")
    if not _is_finite_number(tolerance) or not 0 < tolerance <= 1:
        raise QuantResearchError("tolerance must be finite and between 0 and 1")
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or not 1 <= max_iterations <= 10_000:
        raise QuantResearchError("max_iterations must be an integer between 1 and 10000")
    discount = math.exp(-rate * maturity)
    intrinsic = max(0.0, spot - strike * discount) if option_type == "call" else max(0.0, strike * discount - spot)
    upper_bound = price + spot + strike
    if price <= intrinsic + 1e-10:
        raise QuantResearchError("option price is at or below intrinsic value; implied volatility is not identified")
    low, high = 1e-8, 5.0
    if black_scholes_greeks(spot, strike, maturity, rate, high, option_type=option_type)["price"] < price:
        raise QuantResearchError("option price exceeds the bisection volatility bracket")
    for _ in range(max_iterations):
        mid = 0.5 * (low + high)
        model = black_scholes_greeks(spot, strike, maturity, rate, mid, option_type=option_type)["price"]
        if model < price:
            low = mid
        else:
            high = mid
        if high - low < tolerance:
            break
    implied = 0.5 * (low + high)
    return result_envelope("implied_volatility_from_price", {
        "implied_volatility": implied,
        "model_price_at_implied": black_scholes_greeks(spot, strike, maturity, rate, implied, option_type=option_type)["price"],
        "price_residual": black_scholes_greeks(spot, strike, maturity, rate, implied, option_type=option_type)["price"] - price,
        "iterations": max_iterations,
        "limitations": ["Theoretical Black-Scholes inversion of a caller-supplied price; not a calibrated market quote."],
    }, inputs={"price": price, "spot": spot, "strike": strike, "maturity": maturity, "rate": rate, "option_type": option_type})


def realized_volatility_from_returns(returns: Any, *, periods_per_year: float = 252.0) -> dict[str, Any]:
    """Annualized realized volatility from a caller-supplied return series."""
    if not _is_finite_number(periods_per_year) or not 0 < periods_per_year <= 31_536_000:
        raise QuantResearchError("periods_per_year must be finite and between 0 and 31536000")
    try:
        raw = np.asarray(returns)
        arr = np.asarray(returns, dtype=float)
    except (TypeError, ValueError):
        raise QuantResearchError("returns must be a finite 1-D series with at least 3 elements") from None
    if raw.dtype == bool or arr.ndim != 1 or arr.size < 3 or not np.all(np.isfinite(arr)):
        raise QuantResearchError("returns must be a finite 1-D series with at least 3 elements")
    daily = float(np.std(arr, ddof=1))
    return result_envelope("realized_volatility_from_returns", {
        "annualized_realized_volatility": daily * math.sqrt(periods_per_year),
        "period_volatility": daily,
        "observations": int(arr.size),
        "periods_per_year": periods_per_year,
        "limitations": ["Descriptive historical dispersion; not a forecast of future volatility."],
    }, inputs={"observations": int(arr.size), "periods_per_year": periods_per_year})


def delta_hedging_research(
    spot: float,
    strike: float,
    maturity: float,
    rate: float,
    implied_vol: float,
    realized_vol: float,
    *,
    hedges_per_year: int = 12,
    paths: int = 100,
    dt_days: float = 1.0,
    seed: int = 202712,
) -> dict[str, Any]:
    """Discrete delta-hedging P&L distribution and Monte Carlo verification."""
    if isinstance(hedges_per_year, bool) or not isinstance(hedges_per_year, int) or not 1 <= hedges_per_year <= 252:
        raise QuantResearchError("hedges_per_year must be an integer between 1 and 252")
    if isinstance(paths, bool) or not isinstance(paths, int) or not 10 <= paths <= 2000:
        raise QuantResearchError("paths must be an integer between 10 and 2000")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise QuantResearchError("seed must be an integer between 0 and 2**32-1")
    if not _is_finite_number(realized_vol) or realized_vol < 0:
        raise QuantResearchError("realized_vol must be non-negative and finite")
    if not _is_finite_number(dt_days) or not 0 < dt_days <= 365:
        raise QuantResearchError("dt_days must be finite and between 0 and 365")
    if not _is_finite_number(maturity) or not 0 < maturity <= 30:
        raise QuantResearchError("maturity must be finite and between 0 and 30 years for delta-hedging research")

    base = black_scholes_greeks(spot, strike, maturity, rate, implied_vol, option_type="call")
    steps = max(2, int(round(maturity * 365.0 / dt_days)))
    if steps > 200_000:
        raise QuantResearchError("delta-hedging step count exceeds supported bound (200000)")
    step_years = maturity / steps
    rebalance_every = max(1, int(round(steps / hedges_per_year)))
    rng = np.random.default_rng(seed)
    pnl = np.zeros(paths, dtype=float)

    for path in range(paths):
        s = spot
        delta, cash = base["delta"], base["price"] - base["delta"] * spot
        for step in range(steps):
            shock = math.exp((rate - 0.5 * realized_vol ** 2) * step_years
                             + realized_vol * math.sqrt(step_years) * float(rng.standard_normal()))
            s_next = s * shock
            cash *= math.exp(rate * step_years)
            if (step + 1) % rebalance_every == 0 or step + 1 == steps:
                remaining = maturity - (step + 1) * step_years
                new_delta = 0.0 if remaining <= 1e-12 else black_scholes_greeks(
                    s_next, strike, remaining, rate, implied_vol, option_type="call"
                )["delta"]
                cash -= (new_delta - delta) * s_next
                delta = new_delta
            s = s_next
        terminal_option = max(0.0, s - strike)
        pnl[path] = terminal_option + cash - delta * s

    gamma = base["gamma"]
    dollar_gamma = base["dollar_gamma_per_1_vol_squared"]
    expected_pnl = 0.5 * dollar_gamma * (realized_vol ** 2 - implied_vol ** 2) * maturity
    return result_envelope(
        "delta_hedging_research",
        {
            "theoretical_initial": {
                "price": base["price"], "delta": base["delta"], "gamma": gamma,
                "theta_per_day": base["theta_per_day"], "vega_per_1_vol": base["vega_per_1_vol"],
                "breakeven_volatility": base["breakeven_volatility"],
            },
            "implied_volatility": implied_vol,
            "realized_volatility": realized_vol,
            "volatility_edge": realized_vol - implied_vol,
            "hedges_per_year": hedges_per_year,
            "simulated_paths": paths,
            "seed": seed,
            "pnl_distribution": {
                "mean": float(np.mean(pnl)),
                "std": float(np.std(pnl, ddof=1)),
                "p05": float(np.percentile(pnl, 5)),
                "p50": float(np.percentile(pnl, 50)),
                "p95": float(np.percentile(pnl, 95)),
                "loss_probability": float(np.mean(pnl < 0)),
            },
            "gamma_theta_expected_pnl": expected_pnl,
            "frequency_sensitivity": [
                {
                    "hedges_per_year": freq,
                    "mc_mean_pnl": float(np.mean(_hedge_pnl_batch(
                        spot, strike, maturity, rate, implied_vol, realized_vol, freq, max(30, paths // 3), step_years, seed + freq,
                    ))),
                }
                for freq in sorted({1, 4, 12, 26, 52, hedges_per_year})
            ],
            "model_limitations": [
                "Frictionless continuous-time Black-Scholes assumptions; no bid/ask, fees, financing spread or jumps.",
                "Monte Carlo P&L is a simulation under the chosen realized volatility, not observed market data.",
                "No hedge is executed or recommended; this is an educational attribution study.",
            ],
        },
        inputs={"spot": spot, "strike": strike, "maturity": maturity, "rate": rate, "implied_vol": implied_vol, "realized_vol": realized_vol, "hedges_per_year": hedges_per_year, "paths": paths, "seed": seed},
    )


def _hedge_pnl_batch(spot, strike, maturity, rate, implied_vol, realized_vol, hedges_per_year, paths, step_years, seed) -> np.ndarray:
    steps = max(2, int(round(maturity / step_years)))
    rebalance_every = max(1, int(round(steps / hedges_per_year)))
    rng = np.random.default_rng(seed)
    base = black_scholes_greeks(spot, strike, maturity, rate, implied_vol, option_type="call")
    pnl = np.zeros(paths)
    for path in range(paths):
        s = spot
        delta, cash = base["delta"], base["price"] - base["delta"] * spot
        for step in range(steps):
            s *= math.exp((rate - 0.5 * realized_vol ** 2) * step_years + realized_vol * math.sqrt(step_years) * float(rng.standard_normal()))
            cash *= math.exp(rate * step_years)
            if (step + 1) % rebalance_every == 0 or step + 1 == steps:
                remaining = maturity - (step + 1) * step_years
                new_delta = 0.0 if remaining <= 1e-12 else black_scholes_greeks(s, strike, remaining, rate, implied_vol, option_type="call")["delta"]
                cash -= (new_delta - delta) * s
                delta = new_delta
        pnl[path] = max(0.0, s - strike) + cash - delta * s
    return pnl
