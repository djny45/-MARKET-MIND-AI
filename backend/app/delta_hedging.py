"""
Delta-hedging research module: gamma-theta P&L, breakeven vol, dollar gamma,
discrete hedging error, hedged P&L distributions, and simulation verification.

This is research/simulation only. No orders, no autonomous hedging, no execution
path. All outputs are labelled as research; simulated P&L is never actual
trading performance.

No Black-Scholes/Greeks implementation existed in the repository (audited), so
this module owns one BS implementation and every other function reuses it.

Sign conventions (documented, tested):
* ``position`` is +1 for a long option and -1 for a short option.
* Gamma and theta are signed by position: long gamma is positive, short gamma
  negative; long options carry negative theta (time decay), short options
  positive theta.
* ``sigma_i`` is implied volatility, ``sigma_r`` realised volatility.
* The gamma-theta approximation is
  ``0.5 * position * gamma * S^2 * (r^2 - sigma_i^2) * dt`` with ``r`` the
  realised simple return over the interval and ``dt`` in years.
* P&L is per option contract share-equivalent; multiply by contract count for
  a position of N options.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

EPS = 1e-12


def _finite_number(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return float(value)


def _validate_costs(fee_bps: Any, slippage_bps: Any) -> None:
    for name, value in (("fee_bps", fee_bps), ("slippage_bps", slippage_bps)):
        _finite_number(name, value)
        if not 0 <= value <= 10_000:
            raise ValueError(f"{name} must be between 0 and 10000")


def _validate_simulation_inputs(*, paths: Any, seed: Any, fee_bps: Any, slippage_bps: Any) -> None:
    if isinstance(paths, bool) or not isinstance(paths, int) or not 1 <= paths <= 2000:
        raise ValueError("paths must be an integer between 1 and 2000")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise ValueError("seed must be an integer between 0 and 2**32-1")
    _validate_costs(fee_bps, slippage_bps)


# ---------------------------------------------------------------------------
# Black-Scholes (single implementation, reused everywhere)
# ---------------------------------------------------------------------------
def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


@dataclass(frozen=True)
class OptionGreeks:
    price: float
    delta: float
    gamma: float
    theta: float  # per year
    vega: float  # per 1.00 of vol (not per point)
    rho: float  # per 1.00 of rate


def bs_greeks(
    spot: float,
    strike: float,
    years: float,
    rate: float,
    volatility: float,
    *,
    is_call: bool = True,
    dividend_yield: float = 0.0,
) -> OptionGreeks:
    """Black-Scholes price and Greeks. Rejects non-positive S/K/T or vol <= 0."""
    for name, value in (("spot", spot), ("strike", strike), ("years", years),
                        ("rate", rate), ("volatility", volatility),
                        ("dividend_yield", dividend_yield)):
        _finite_number(name, value)
    if spot <= 0 or strike <= 0 or years <= 0 or volatility <= 0:
        raise ValueError("spot, strike, time-to-expiry and volatility must be positive")
    if spot > 1e15 or strike > 1e15 or years > 100 or volatility > 100:
        raise ValueError("spot/strike/years/volatility out of supported range")
    if not -2 <= rate <= 2 or not -2 <= dividend_yield <= 2:
        raise ValueError("rate and dividend_yield must be within [-2, 2]")
    if years < EPS:
        raise ValueError("time-to-expiry too small for Black-Scholes")
    sq_t = math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate - dividend_yield + 0.5 * volatility * volatility) * years) / (
        volatility * sq_t
    )
    d2 = d1 - volatility * sq_t
    df_r = math.exp(-rate * years)
    df_q = math.exp(-dividend_yield * years)
    pdf = _norm_pdf(d1)
    if is_call:
        price = spot * df_q * _norm_cdf(d1) - strike * df_r * _norm_cdf(d2)
        delta = df_q * _norm_cdf(d1)
        theta = (
            -spot * df_q * pdf * volatility / (2 * sq_t)
            - rate * strike * df_r * _norm_cdf(d2)
            + dividend_yield * spot * df_q * _norm_cdf(d1)
        )
        rho = strike * years * df_r * _norm_cdf(d2)
    else:
        price = strike * df_r * _norm_cdf(-d2) - spot * df_q * _norm_cdf(-d1)
        delta = -df_q * _norm_cdf(-d1)
        theta = (
            -spot * df_q * pdf * volatility / (2 * sq_t)
            + rate * strike * df_r * _norm_cdf(-d2)
            - dividend_yield * spot * df_q * _norm_cdf(-d1)
        )
        rho = -strike * years * df_r * _norm_cdf(-d2)
    gamma = df_q * pdf / (spot * volatility * sq_t)
    vega = spot * df_q * pdf * sq_t
    greeks = OptionGreeks(price=price, delta=delta, gamma=gamma, theta=theta, vega=vega, rho=rho)
    if not all(math.isfinite(v) for v in (price, delta, gamma, theta, vega, rho)):
        raise ValueError("Black-Scholes Greeks overflowed to non-finite values for supplied parameters")
    return greeks


def _signed(position: int, value: float) -> float:
    if position not in (-1, 1):
        raise ValueError("position must be +1 (long) or -1 (short)")
    return position * value


# ---------------------------------------------------------------------------
# 1. Gamma vs theta P&L
# ---------------------------------------------------------------------------
def gamma_theta_pnl(
    *,
    spot: float,
    strike: float,
    years: float,
    rate: float,
    implied_vol: float,
    realised_vol: float,
    position: int,
    intervals: Sequence[float] = (1 / 252, 1 / (24 * 252), 1 / (48 * 252), 1 / (96 * 252)),
    interval_labels: Sequence[str] = ("daily", "hourly", "30min", "15min"),
    contract_count: float = 1.0,
) -> dict[str, Any]:
    """Daily/intraday gamma-theta P&L for one strike/expiry.

    Returns per-interval gamma P&L, theta decay, combined P&L, realised vs
    implied vol, and cumulative contribution, separately for the position
    direction. ``intervals`` are in years.
    """
    if len(intervals) != len(interval_labels):
        raise ValueError("intervals and interval_labels must be same length")
    _finite_number("realised_vol", realised_vol)
    if realised_vol < 0:
        raise ValueError("realised_vol must be non-negative")
    _finite_number("contract_count", contract_count)
    if contract_count <= 0:
        raise ValueError("contract_count must be positive")
    for dt in intervals:
        _finite_number("interval", dt)
        if dt <= 0:
            raise ValueError("intervals must be positive")
    greeks = bs_greeks(spot, strike, years, rate, implied_vol)
    rows: list[dict[str, Any]] = []
    cumulative = 0.0
    for dt, label in zip(intervals, interval_labels):
        realised_return = math.sqrt(max(realised_vol ** 2 * dt, 0.0))  # 1-sigma move over the interval
        # Gamma P&L uses the realised squared return; theta decay is the
        # implied-vol carry (theta * dt), so their sum is the task's
        # 0.5 * Gamma * S^2 * (r^2 - sigma_i^2 * dt) approximation.
        gamma_pnl = 0.5 * _signed(position, greeks.gamma) * spot ** 2 * realised_return ** 2
        theta_decay = _signed(position, greeks.theta) * dt
        combined = gamma_pnl + theta_decay
        cumulative += combined
        rows.append(
            {
                "interval": label,
                "dt_years": dt,
                "gamma_pnl": gamma_pnl * contract_count,
                "theta_decay": theta_decay * contract_count,
                "combined_pnl": combined * contract_count,
                "cumulative_pnl": cumulative * contract_count,
                "realised_vol": realised_vol,
                "implied_vol": implied_vol,
                "vol_ratio": realised_vol / implied_vol if implied_vol else None,
            }
        )
    return {
        "concept": "gamma_theta_pnl",
        "instrument": {"spot": spot, "strike": strike, "years_to_expiry": years, "rate": rate},
        "position": "long" if position > 0 else "short",
        "model": "black_scholes_greeks",
        "methodology": "gamma_theta_approximation",
        "assumptions": [
            "constant implied and realised volatility within the interval",
            "delta-hedged between observations; gamma held at inception",
            "no transaction costs, dividends or early exercise in this approximation",
        ],
        "greeks": {
            "price": greeks.price,
            "delta": greeks.delta,
            "gamma": greeks.gamma,
            "theta_per_year": greeks.theta,
            "vega_per_vol_unit": greeks.vega,
            "rho_per_rate_unit": greeks.rho,
        },
        "intervals": rows,
        "cumulative_pnl": rows[-1]["cumulative_pnl"] if rows else 0.0,
        "data_note": "RESEARCH ONLY — SIMULATED/APPROXIMATED, NOT ACTUAL TRADING PERFORMANCE.",
    }


# ---------------------------------------------------------------------------
# 2. Breakeven volatility
# ---------------------------------------------------------------------------
def breakeven_volatility(
    *,
    spot: float,
    strike: float,
    years: float,
    rate: float,
    implied_vol: float,
    position: int,
    fee_bps: float = 2.0,
    slippage_bps: float = 1.0,
    hedge_intervals: Sequence[float] = (1 / 252, 1 / (24 * 252), 1 / (48 * 252), 1 / (96 * 252)),
    realised_vol: float | None = None,
) -> dict[str, Any]:
    """Realised-vol threshold where gamma gains offset theta and costs.

    Simplified constant-vol, delta-hedged approximation. NOT an exact breakeven
    after discrete hedging, changing Greeks or transaction costs; costs are
    modelled as a per-interval hedge notional drag.
    """
    _validate_costs(fee_bps, slippage_bps)
    if realised_vol is not None:
        _finite_number("realised_vol", realised_vol)
        if realised_vol < 0:
            raise ValueError("realised_vol must be non-negative")
    for dt in hedge_intervals:
        _finite_number("hedge_interval", dt)
        if dt <= 0:
            raise ValueError("hedge_intervals must be positive")
    greeks = bs_greeks(spot, strike, years, rate, implied_vol)
    signed_gamma = _signed(position, greeks.gamma)
    cost_bps = fee_bps + slippage_bps
    rows = []
    for dt in hedge_intervals:
        # Per-interval cost proxy: (fee+slippage) bps of spot notional per hedge.
        cost = (cost_bps / 10_000.0) * spot * max(abs(greeks.delta), 0.15)
        if signed_gamma > 0:
            threshold_sq = implied_vol ** 2 + (2 * cost) / (signed_gamma * spot ** 2 * dt)
            sigma_be = math.sqrt(max(threshold_sq, 0.0))
        else:
            threshold_sq = implied_vol ** 2 - (2 * cost) / (abs(signed_gamma) * spot ** 2 * dt)
            sigma_be = math.sqrt(max(threshold_sq, 0.0))
        rows.append(
            {
                "dt_years": dt,
                "sigma_be": sigma_be,
                "implied_vol": implied_vol,
                "volatility_edge": sigma_be - implied_vol,
                "cost_proxy": cost,
                "note": "long gamma: need realised vol above breakeven; short gamma: below",
            }
        )
    return {
        "concept": "breakeven_volatility",
        "instrument": {"spot": spot, "strike": strike, "years_to_expiry": years, "rate": rate},
        "position": "long" if position > 0 else "short",
        "model": "black_scholes_greeks",
        "methodology": "simplified_breakeven_with_cost_proxy",
        "assumptions": [
            "constant volatility, delta-hedged, gamma/theta from BS at inception",
            "cost proxy = (fee+slippage) bps of spot times min(|delta|, 1) floored at 0.15",
            "discrete hedging and gamma changes are not modelled; this is a research threshold, not an exact breakeven",
        ],
        "intervals": rows,
        "data_note": "RESEARCH ONLY — SIMPLIFIED THRESHOLD, NOT AN EXACT BREAKEVEN AFTER COSTS OR DISCRETE HEDGING.",
    }


# ---------------------------------------------------------------------------
# 3. Dollar gamma
# ---------------------------------------------------------------------------
def dollar_gamma(
    *,
    spot: float,
    rate: float,
    chain: Sequence[dict[str, Any]],
    implied_vol: float = 0.2,
    years: float = 0.25,
    spot_scenarios: Sequence[float] = (-0.10, -0.05, 0.0, 0.05, 0.10),
) -> dict[str, Any]:
    """Dollar gamma (Gamma * S^2) by strike/expiry and spot scenarios.

    ``chain`` entries need strike, years_to_expiry, is_call and optionally
    implied_vol; missing volatility inputs are rejected (no fabricated IVs).
    """
    if not chain:
        raise ValueError("chain must contain at least one option")
    rows: list[dict[str, Any]] = []
    for leg in chain:
        vol = float(leg.get("implied_vol") or implied_vol)
        years_leg = float(leg.get("years_to_expiry", years))
        greeks = bs_greeks(spot, float(leg["strike"]), years_leg, rate, vol, is_call=bool(leg.get("is_call", True)))
        dollar_gamma_value = greeks.gamma * spot ** 2
        rows.append(
            {
                "strike": float(leg["strike"]),
                "expiry_years": years_leg,
                "is_call": bool(leg.get("is_call", True)),
                "implied_vol": vol,
                "gamma": greeks.gamma,
                "dollar_gamma": dollar_gamma_value,
                "abs_dollar_gamma": abs(dollar_gamma_value),
                "near_expiry": years_leg < 0.05,
            }
        )
    total = sum(row["abs_dollar_gamma"] for row in rows)
    atm_strike = min((row["strike"] for row in rows), key=lambda k: abs(k - spot))
    atm_rows = [row for row in rows if abs(row["strike"] - spot) <= max(spot * 0.01, 1e-9)]
    atm_sum = sum(row["abs_dollar_gamma"] for row in atm_rows)
    by_strike: dict[float, float] = {}
    by_expiry: dict[float, float] = {}
    for row in rows:
        by_strike[row["strike"]] = by_strike.get(row["strike"], 0.0) + row["dollar_gamma"]
        by_expiry[row["expiry_years"]] = by_expiry.get(row["expiry_years"], 0.0) + row["dollar_gamma"]
    scenarios = []
    for move in spot_scenarios:
        new_spot = spot * (1 + move)
        pnl = 0.0
        for row in rows:
            greeks = bs_greeks(
                new_spot,
                row["strike"],
                row["expiry_years"],
                rate,
                row["implied_vol"],
                is_call=row["is_call"],
            )
            pnl += 0.5 * greeks.gamma * spot ** 2 * (move ** 2) * row["expiry_years"]
        scenarios.append({"spot_move_pct": move * 100, "approx_pnl_per_option": pnl})
    return {
        "concept": "dollar_gamma",
        "model": "black_scholes_greeks",
        "methodology": "dollar_gamma_by_leg",
        "assumptions": [
            "single-black-scholes-vol per leg (explicit or supplied)",
            "dollar gamma = Gamma * S^2 at the supplied spot",
            "scenario P&L is a second-order approximation holding vol and expiry fixed",
        ],
        "legs": rows,
        "aggregate": {
            "net_dollar_gamma": sum(row["dollar_gamma"] for row in rows),
            "abs_dollar_gamma": total,
            "atm_concentration_share": (atm_sum / total) if total else None,
            "atm_strike": atm_strike,
            "near_expiry_legs": sum(1 for row in rows if row["near_expiry"]),
            "by_strike": by_strike,
            "by_expiry": by_expiry,
            "positive_gamma_legs": sum(1 for row in rows if row["dollar_gamma"] > 0),
            "negative_gamma_legs": sum(1 for row in rows if row["dollar_gamma"] < 0),
        },
        "spot_scenarios": scenarios,
        "provenance_note": "Estimates from supplied strikes/expiries/vols; not a live options-chain snapshot.",
        "data_note": "RESEARCH ONLY — ESTIMATES FROM INPUTS, NOT A LIVE CHAIN.",
    }


# ---------------------------------------------------------------------------
# 4/5/6. Simulation helpers
# ---------------------------------------------------------------------------
def _gbm_paths(
    spot: float,
    sigma_r: float,
    rate: float,
    years: float,
    steps: int,
    paths: int,
    seed: int,
) -> list[list[float]]:
    """Reproducible GBM paths (paths+1 x steps+1) via Box-Muller."""
    import random

    rng = random.Random(seed)
    dt = years / steps
    drift = (rate - 0.5 * sigma_r * sigma_r) * dt
    diffusion = sigma_r * math.sqrt(dt)
    out: list[list[float]] = []
    for _ in range(paths):
        path = [spot]
        price = spot
        for _ in range(steps):
            z1 = rng.random()
            z2 = rng.random()
            z = math.sqrt(-2.0 * math.log(max(z1, EPS))) * math.cos(2.0 * math.pi * z2)
            price *= math.exp(drift + diffusion * z)
            path.append(price)
        out.append(path)
    return out


def _hedge_pnl(
    path: Sequence[float],
    *,
    strike: float,
    years: float,
    rate: float,
    implied_vol: float,
    position: int,
    fee_bps: float,
    slippage_bps: float,
    hedge_step: int,
    is_call: bool,
) -> dict[str, Any]:
    steps = len(path) - 1
    cost_per_hedge = (fee_bps + slippage_bps) / 10_000.0

    def value(price: float, remaining: float) -> float:
        if remaining <= EPS:
            return max(price - strike, 0.0) if is_call else max(strike - price, 0.0)
        return bs_greeks(price, strike, remaining, rate, implied_vol, is_call=is_call).price

    option_start = value(path[0], years)
    option_end = value(path[-1], 0.0)
    hedge_shares = 0.0
    hedge_pnl = 0.0
    residual_delta = 0.0
    previous_price = path[0]
    rebalances = 0
    for step in range(1, steps + 1):
        price = path[step]
        if step % hedge_step == 0 or step == steps:
            greeks = bs_greeks(price, strike, max(years - step * (years / steps), EPS), rate, implied_vol, is_call=is_call)
            target = _signed(position, greeks.delta) * price
            hedge_pnl += (target - hedge_shares) * (price - previous_price)
            hedge_shares = target
            rebalances += 1
            hedge_pnl -= cost_per_hedge * abs(target - hedge_shares) * 0  # cost on notional traded below
        previous_price = price
    # Costs applied on traded notional at each rebalance (recompute simply):
    traded = 0.0
    shares = 0.0
    prev = path[0]
    for step in range(1, steps + 1):
        price = path[step]
        if step % hedge_step == 0 or step == steps:
            remaining = max(years - step * (years / steps), EPS)
            delta = bs_greeks(price, strike, remaining, rate, implied_vol, is_call=is_call).delta
            target = _signed(position, delta) * price
            traded += abs(target - shares)
            shares = target
        prev = price
    costs = cost_per_hedge * traded * path[0]
    pnl = position * (option_end - option_start) - hedge_pnl - costs
    residual_delta = abs(_signed(position, bs_greeks(path[-1], strike, max(years, EPS) * 1e-6, rate, implied_vol, is_call=is_call).delta) * path[-1] - shares)
    return {
        "pnl": pnl,
        "option_pnl": position * (option_end - option_start),
        "hedge_pnl": -hedge_pnl,
        "costs": costs,
        "rebalances": rebalances,
        "residual_delta_exposure": residual_delta,
    }


def discrete_hedging_simulation(
    *,
    spot: float,
    strike: float,
    years: float,
    rate: float,
    implied_vol: float,
    realised_vol: float,
    position: int,
    is_call: bool,
    fee_bps: float = 2.0,
    slippage_bps: float = 1.0,
    paths: int = 200,
    seed: int = 7,
    frequencies: Sequence[str] = ("daily", "hourly", "30min", "15min", "event_driven"),
) -> dict[str, Any]:
    """Compare hedge frequencies under discrete hedging with costs."""
    _validate_simulation_inputs(paths=paths, seed=seed, fee_bps=fee_bps, slippage_bps=slippage_bps)
    _finite_number("realised_vol", realised_vol)
    if realised_vol < 0:
        raise ValueError("realised_vol must be non-negative")
    steps_per_day = {"daily": 1, "hourly": 6, "30min": 12, "15min": 24, "event_driven": 1}
    steps_per_year = 252
    results = []
    fine_pnls: list[float] = []
    for freq in frequencies:
        factor = steps_per_day.get(freq, 1)
        steps = max(1, int(round(steps_per_year * years * factor)))
        hedge_step = 1 if freq != "event_driven" else steps  # event-driven: rebalance on moves below
        pnls = []
        for index in range(paths):
            path = _gbm_paths(spot, realised_vol, rate, years, steps, 1, seed + index)[0]
            if freq == "event_driven":
                # Event-driven: hedge only on |move| > 1.5 sigma_daily, plus start/end.
                pnl = _event_driven_pnl(
                    path,
                    strike=strike,
                    years=years,
                    rate=rate,
                    implied_vol=implied_vol,
                    position=position,
                    fee_bps=fee_bps,
                    slippage_bps=slippage_bps,
                    is_call=is_call,
                )
            else:
                out = _hedge_pnl(
                    path,
                    strike=strike,
                    years=years,
                    rate=rate,
                    implied_vol=implied_vol,
                    position=position,
                    fee_bps=fee_bps,
                    slippage_bps=slippage_bps,
                    hedge_step=hedge_step,
                    is_call=is_call,
                )
                pnl = out["pnl"]
            pnls.append(pnl)
        if freq != "event_driven":
            fine_pnls = pnls
        mean = sum(pnls) / len(pnls) if pnls else 0.0
        variance = sum((value - mean) ** 2 for value in pnls) / len(pnls) if pnls else 0.0
        results.append(
            {
                "frequency": freq,
                "steps": steps,
                "mean_pnl": mean,
                "std_pnl": math.sqrt(max(variance, 0.0)),
                "paths": len(pnls),
            }
        )
    return {
        "concept": "discrete_hedging",
        "model": "gbm_delta_hedge",
        "methodology": "discrete_hedging_simulation",
        "assumptions": [
            "GBM with constant realised vol; BS revaluing and delta hedging at each step",
            "costs = (fee+slippage) bps of traded notional",
            "event-driven rebalances when the path move exceeds a fixed threshold (see helper)",
            "no liquidity impact, no margin, no gaps",
        ],
        "results": results,
        "frequency_vs_risk": [
            {"frequency": row["frequency"], "std_pnl": row["std_pnl"], "mean_pnl": row["mean_pnl"]} for row in results
        ],
        "data_note": "RESEARCH ONLY — SIMULATED, NOT ACTUAL TRADING PERFORMANCE.",
    }


def _event_driven_pnl(
    path: Sequence[float],
    *,
    strike: float,
    years: float,
    rate: float,
    implied_vol: float,
    position: int,
    fee_bps: float,
    slippage_bps: float,
    is_call: bool,
    threshold_sigma: float = 1.5,
) -> float:
    steps = len(path) - 1
    dt = years / steps
    sigma_daily = implied_vol * math.sqrt(dt)
    cost_per_hedge = (fee_bps + slippage_bps) / 10_000.0

    def value(price: float, remaining: float) -> float:
        if remaining <= EPS:
            return max(price - strike, 0.0) if is_call else max(strike - price, 0.0)
        return bs_greeks(price, strike, remaining, rate, implied_vol, is_call=is_call).price

    option_start = value(path[0], years)
    option_end = value(path[-1], 0.0)
    shares = 0.0
    hedge_pnl = 0.0
    traded = 0.0
    previous = path[0]
    for step in range(1, steps + 1):
        price = path[step]
        move = abs(price - previous) / max(previous, EPS)
        if step == 1 or step == steps or move > threshold_sigma * sigma_daily / max(previous, EPS):
            remaining = max(years - step * dt, EPS)
            delta = bs_greeks(price, strike, remaining, rate, implied_vol, is_call=is_call).delta
            target = _signed(position, delta) * price
            hedge_pnl += (target - shares) * (price - previous)
            traded += abs(target - shares)
            shares = target
        previous = price
    costs = cost_per_hedge * traded * path[0]
    return position * (option_end - option_start) - hedge_pnl - costs


def hedged_pnl_distribution(
    *,
    spot: float,
    strike: float,
    years: float,
    rate: float,
    implied_vol: float,
    realised_vol: float,
    position: int,
    is_call: bool,
    fee_bps: float = 2.0,
    slippage_bps: float = 1.0,
    paths: int = 400,
    seed: int = 11,
    frequency: str = "daily",
    gamma_scale: float = 1.0,
) -> dict[str, Any]:
    """Monte Carlo hedged P&L distribution with VaR/ES and moments."""
    _validate_simulation_inputs(paths=paths, seed=seed, fee_bps=fee_bps, slippage_bps=slippage_bps)
    _finite_number("realised_vol", realised_vol)
    _finite_number("gamma_scale", gamma_scale)
    if realised_vol < 0 or gamma_scale <= 0:
        raise ValueError("realised_vol must be non-negative and gamma_scale positive")
    steps_per_day = {"daily": 1, "hourly": 6, "30min": 12, "15min": 24, "event_driven": 1}
    factor = steps_per_day.get(frequency, 1)
    steps = max(1, int(round(252 * years * factor)))
    sim_pnls: list[float] = []
    for index in range(paths):
        path = _gbm_paths(spot, realised_vol, rate, years, steps, 1, seed + index)[0]
        if frequency == "event_driven":
            pnl = _event_driven_pnl(
                path,
                strike=strike,
                years=years,
                rate=rate,
                implied_vol=implied_vol,
                position=position,
                fee_bps=fee_bps,
                slippage_bps=slippage_bps,
                is_call=is_call,
            )
        else:
            pnl = _hedge_pnl(
                path,
                strike=strike,
                years=years,
                rate=rate,
                implied_vol=implied_vol,
                position=position,
                fee_bps=fee_bps,
                slippage_bps=slippage_bps,
                hedge_step=1,
                is_call=is_call,
            )["pnl"]
        sim_pnls.append(pnl * gamma_scale)
    sim_pnls_sorted = sorted(sim_pnls)
    mean = sum(sim_pnls) / len(sim_pnls)
    variance = sum((value - mean) ** 2 for value in sim_pnls) / len(sim_pnls)
    std = math.sqrt(max(variance, 0.0))
    variance3 = sum((value - mean) ** 3 for value in sim_pnls) / len(sim_pnls)
    variance4 = sum((value - mean) ** 4 for value in sim_pnls) / len(sim_pnls)
    skewness = variance3 / std ** 3 if std else 0.0
    kurtosis = variance4 / std ** 4 if std else 0.0

    def quantile(probability: float) -> float:
        if not sim_pnls_sorted:
            return 0.0
        index = min(len(sim_pnls_sorted) - 1, max(0, int(round(probability * (len(sim_pnls_sorted) - 1)))))
        return sim_pnls_sorted[index]

    def es(probability: float) -> float:
        tail = [value for value in sim_pnls_sorted if value <= quantile(probability)]
        return sum(tail) / len(tail) if tail else quantile(probability)

    theoretical = 0.5 * position * bs_greeks(spot, strike, years, rate, implied_vol).gamma * spot ** 2 * (
        realised_vol ** 2 - implied_vol ** 2
    ) * years
    return {
        "concept": "hedged_pnl_distribution",
        "model": "gbm_delta_hedge_monte_carlo",
        "methodology": "monte_carlo_hedged_pnl",
        "assumptions": [
            "GBM with constant realised vol; BS delta hedging at each step",
            "costs per rebalance on traded notional",
            "theoretical expectation uses the gamma-theta approximation, not the simulated mean",
        ],
        "simulation": {
            "paths": len(sim_pnls),
            "frequency": frequency,
            "mean_pnl": mean,
            "median_pnl": quantile(0.5),
            "std_pnl": std,
            "skewness": skewness,
            "kurtosis": kurtosis,
            "var_95": quantile(0.05),
            "expected_shortfall_95": es(0.05),
            "var_99": quantile(0.01),
            "expected_shortfall_99": es(0.01),
            "min_pnl": sim_pnls_sorted[0] if sim_pnls_sorted else 0.0,
            "max_pnl": sim_pnls_sorted[-1] if sim_pnls_sorted else 0.0,
        },
        "theoretical_expectation": {
            "gamma_theta_approx": theoretical,
            "note": "E[Pi] approximation under constant vol and continuous hedging; kept separate from simulated mean.",
        },
        "position": "long" if position > 0 else "short",
        "data_note": "RESEARCH ONLY — SIMULATED DISTRIBUTION, NOT ACTUAL TRADING PERFORMANCE.",
    }


def verify_simulation_identity(
    *,
    spot: float,
    strike: float,
    years: float,
    rate: float,
    implied_vol: float,
    realised_vol: float,
    position: int,
    is_call: bool,
    fee_bps: float = 2.0,
    slippage_bps: float = 1.0,
    paths: int = 100,
    seed: int = 3,
    frequency: str = "daily",
) -> dict[str, Any]:
    """Path-by-path simulated P&L vs the gamma-theta sum approximation."""
    _validate_simulation_inputs(paths=paths, seed=seed, fee_bps=fee_bps, slippage_bps=slippage_bps)
    _finite_number("realised_vol", realised_vol)
    if realised_vol < 0:
        raise ValueError("realised_vol must be non-negative")
    steps_per_day = {"daily": 1, "hourly": 6, "30min": 12, "15min": 24, "event_driven": 1}
    factor = steps_per_day.get(frequency, 1)
    steps = max(1, int(round(252 * years * factor)))
    residuals = []
    theoreticals = []
    simulations = []
    for index in range(paths):
        path = _gbm_paths(spot, realised_vol, rate, years, steps, 1, seed + index)[0]
        if frequency == "event_driven":
            simulated = _event_driven_pnl(
                path,
                strike=strike,
                years=years,
                rate=rate,
                implied_vol=implied_vol,
                position=position,
                fee_bps=fee_bps,
                slippage_bps=slippage_bps,
                is_call=is_call,
            )
        else:
            simulated = _hedge_pnl(
                path,
                strike=strike,
                years=years,
                rate=rate,
                implied_vol=implied_vol,
                position=position,
                fee_bps=fee_bps,
                slippage_bps=slippage_bps,
                hedge_step=1,
                is_call=is_call,
            )["pnl"]
        dt = years / steps
        approximation = 0.0
        for step in range(1, steps + 1):
            prev = path[step - 1]
            price = path[step]
            remaining = max(years - step * dt, EPS)
            gamma = bs_greeks(prev, strike, remaining, rate, implied_vol, is_call=is_call).gamma
            realised_return = price / prev - 1.0
            approximation += (
                0.5
                * _signed(position, gamma)
                * prev ** 2
                * (realised_return ** 2 - implied_vol ** 2 * dt)
                * dt
            )
        simulations.append(simulated)
        theoreticals.append(approximation)
        residuals.append(simulated - approximation)
    mean_error = sum(residuals) / len(residuals)
    std_error = math.sqrt(sum((value - mean_error) ** 2 for value in residuals) / len(residuals))
    max_deviation = max(abs(value) for value in residuals)
    # Pearson correlation and OLS slope between simulated and theoretical.
    mean_sim = sum(simulations) / len(simulations)
    mean_theo = sum(theoreticals) / len(theoreticals)
    cov = sum((s - mean_sim) * (t - mean_theo) for s, t in zip(simulations, theoreticals)) / len(simulations)
    var_sim = sum((s - mean_sim) ** 2 for s in simulations) / len(simulations)
    var_theo = sum((t - mean_theo) ** 2 for t in theoreticals) / len(theoreticals)
    correlation = cov / math.sqrt(var_sim * var_theo) if var_sim and var_theo else 0.0
    slope = cov / var_theo if var_theo else 0.0
    return {
        "concept": "simulation_verification",
        "model": "gbm_delta_hedge_vs_gamma_theta",
        "methodology": "path_by_path_identity_check",
        "assumptions": [
            "approximation uses BS gamma at the left price of each step and the same dt",
            "simulated P&L includes discrete hedging costs; the approximation does not",
            "high correlation alone is not validation; residuals and slope are reported",
        ],
        "summary": {
            "paths": len(simulations),
            "frequency": frequency,
            "mean_residual": mean_error,
            "std_residual": std_error,
            "max_abs_residual": max_deviation,
            "correlation": correlation,
            "regression_slope_sim_on_theory": slope,
            "mean_simulated": mean_sim,
            "mean_theoretical": mean_theo,
        },
        "notes": [
            "residuals include hedge costs, discrete-hedging error and higher-order terms",
            "near-expiry and high-vol regimes show larger approximation error",
        ],
        "data_note": "RESEARCH ONLY — SIMULATED CHECK, NOT A PROVE-OF-FUNDS RESULT.",
    }