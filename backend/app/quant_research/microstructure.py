"""Educational market-microstructure and execution-cost research models.

All calculations are research-only. No real orders, execution venues or
broker connections exist in this module.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .foundation import QuantResearchError, as_1d_array, result_envelope


def almgren_chriss(
    *,
    shares: float,
    daily_volume: float,
    volatility: float,
    eta: float,
    gamma: float,
    risk_aversion: float,
    horizon_days: float = 1.0,
    slices: int = 10,
) -> dict[str, Any]:
    """Deterministic Almgren-Chriss optimal execution schedule and cost decomposition."""
    for name, value in (("shares", shares), ("daily_volume", daily_volume), ("volatility", volatility),
                        ("eta", eta), ("gamma", gamma), ("risk_aversion", risk_aversion), ("horizon_days", horizon_days)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise QuantResearchError(f"{name} must be non-negative and finite")
    if shares > 1e15 or daily_volume > 1e15 or volatility > 10 or eta > 1e12 or gamma > 1e12 or risk_aversion > 1e12 or horizon_days > 2520:
        raise QuantResearchError("almgren_chriss parameters exceed supported bounds (shares/daily_volume<=1e15, volatility<=10, eta/gamma/risk_aversion<=1e12, horizon_days<=2520)")
    if shares <= 0 or daily_volume <= 0 or volatility <= 0 or risk_aversion <= 0 or horizon_days <= 0:
        raise QuantResearchError("shares, daily_volume, volatility, risk_aversion and horizon_days must be positive")
    if isinstance(slices, bool) or not isinstance(slices, int) or not 1 <= slices <= 252:
        raise QuantResearchError("slices must be an integer between 1 and 252")

    def _kappa(av: float) -> float:
        if not (eta > 0 and gamma > 0):
            return 0.0
        try:
            log_kappa = 0.5 * (math.log(gamma) + math.log(av) - math.log(eta))
        except OverflowError:
            raise QuantResearchError("almgren_chriss kappa overflow for supplied eta/gamma/risk_aversion") from None
        if not math.isfinite(log_kappa) or log_kappa > 350:
            raise QuantResearchError("almgren_chriss kappa overflow for supplied eta/gamma/risk_aversion")
        return math.exp(log_kappa)

    tau = horizon_days / 252.0
    kappa = _kappa(risk_aversion)
    dt = horizon_days / slices
    # Exponential Almgren-Chriss trajectory: remaining inventory decays as sinh(kappa(T-t))/sinh(kappa T)
    times = np.linspace(0.0, horizon_days, slices + 1)
    def _remaining(k: float) -> np.ndarray:
        """sinh(k(T-t))/sinh(kT) in expm1 form stable for large kT."""
        kt = k * horizon_days
        if kt <= 1e-8:
            return shares * (horizon_days - times) / horizon_days
        left = k * (horizon_days - times)
        factor = np.exp(-k * times) * (-np.expm1(-2.0 * left)) / (-np.expm1(-2.0 * kt))
        return shares * np.minimum(1.0, np.maximum(0.0, factor))

    remaining = _remaining(kappa)
    executed = shares - remaining
    slices_qty = np.diff(executed)
    rates = slices_qty / dt
    temporary = float(eta * np.sum(slices_qty ** 2 / dt) / 252.0)
    permanent = 0.5 * gamma * shares ** 2
    timing_risk = 0.5 * risk_aversion * volatility ** 2 * float(np.sum(remaining[:-1] ** 2 * (dt / 252.0)))
    if not (math.isfinite(temporary) and math.isfinite(permanent) and math.isfinite(timing_risk)):
        raise QuantResearchError("almgren_chriss cost overflow for supplied parameters")
    risk_sensitivity = []
    for av in sorted({risk_aversion / 2.0, risk_aversion, risk_aversion * 2.0, risk_aversion * 4.0}):
        k = _kappa(av)
        rem = _remaining(k)
        q = np.diff(shares - rem)
        risk_pen = 0.5 * av * volatility ** 2 * float(np.sum(rem[:-1] * (dt / 252.0)))
        risk_sensitivity.append({"risk_aversion": av, "kappa": k, "timing_risk_penalty": risk_pen, "temporary_impact_cost": float(eta * np.sum(q ** 2 / dt) / 252.0)})
    return result_envelope(
        "almgren_chriss",
        {
            "assumptions": [
                "Deterministic schedule with linear temporary and permanent impact.",
                "Constant volatility, no bid/ask spread, no order-book replenishment dynamics.",
            ],
            "participation_rate": shares / (daily_volume * horizon_days),
            "kappa": kappa,
            "schedule_shares": slices_qty.tolist(),
            "remaining_inventory": remaining.tolist(),
            "temporary_impact_cost": temporary,
            "permanent_impact_cost": permanent,
            "timing_risk_penalty": timing_risk,
            "total_estimated_cost": temporary + permanent + timing_risk,
            "parameter_sensitivity": {"risk_aversion": risk_sensitivity},
            "limitations": [
                "Linear temporary impact and linear permanent impact with deterministic volatility.",
                "Costs are in the same price units as eta/gamma; no live venue or order routing.",
            ],
        },
        inputs={"shares": shares, "daily_volume": daily_volume, "volatility": volatility, "eta": eta, "gamma": gamma,
                "risk_aversion": risk_aversion, "horizon_days": horizon_days, "slices": slices},
    )


def avellaneda_stoikov(
    mid_price: float,
    volatility: float,
    inventory: float,
    risk_aversion: float,
    order_arrival: float,
    time_horizon: float,
    time_remaining: float | None = None,
) -> dict[str, Any]:
    """Reservation price and optimal half-spread from the Avellaneda-Stoikov model."""
    for name, value in (("mid_price", mid_price), ("volatility", volatility), ("order_arrival", order_arrival), ("time_horizon", time_horizon)):
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise QuantResearchError(f"{name} must be positive and finite")
    if not isinstance(inventory, (int, float)) or isinstance(inventory, bool) or not math.isfinite(inventory):
        raise QuantResearchError("inventory must be finite")
    if isinstance(risk_aversion, bool) or not isinstance(risk_aversion, (int, float)) or not math.isfinite(risk_aversion) or risk_aversion <= 0:
        raise QuantResearchError("risk_aversion must be positive")
    remaining = time_horizon if time_remaining is None else time_remaining
    if not isinstance(remaining, (int, float)) or not 0 <= remaining <= time_horizon:
        raise QuantResearchError("time_remaining must be between 0 and time_horizon")
    tau_s = remaining * 252.0  # trading years
    reservation = mid_price - inventory * risk_aversion * volatility ** 2 * tau_s
    half_spread = 0.5 * risk_aversion * volatility ** 2 * tau_s + math.log(1.0 + risk_aversion / order_arrival) / risk_aversion
    inventory_sensitivity = []
    for q in sorted({-inventory, 0.0, inventory, inventory * 2.0}):
        inv_price = mid_price - q * risk_aversion * volatility ** 2 * tau_s
        inventory_sensitivity.append({"inventory": q, "reservation_price": inv_price, "bid": inv_price - half_spread, "ask": inv_price + half_spread})
    return result_envelope(
        "avellaneda_stoikov",
        {
            "assumptions": ["Poisson order arrival", "Exponential utility", "Exogenous Brownian mid-price"],
            "inventory_sensitivity": inventory_sensitivity,
            "reservation_price": reservation,
            "half_spread": half_spread,
            "bid": reservation - half_spread,
            "ask": reservation + half_spread,
            "inventory_skew": reservation - mid_price,
            "limitations": [
                "Assumes Poisson order arrival, exponential utility and exogenous mid-price Brownian motion.",
                "Quotes are theoretical research values, not executable bid/ask offers.",
            ],
        },
        inputs={"mid_price": mid_price, "volatility": volatility, "inventory": inventory, "risk_aversion": risk_aversion,
                "order_arrival": order_arrival, "time_horizon": time_horizon, "time_remaining": remaining},
    )


def kyle_lambda(price_changes: Any, order_flow: Any) -> dict[str, Any]:
    """Estimate Kyle's lambda via OLS of price change on signed order flow."""
    dp = as_1d_array(price_changes, "price_changes", min_length=5)
    q = as_1d_array(order_flow, "order_flow", min_length=len(dp))
    x = q - q.mean()
    y = dp - dp.mean()
    denom = float(np.sum(x ** 2))
    if denom <= 0:
        raise QuantResearchError("order_flow has zero variance")
    lam = float(np.sum(x * y) / denom)
    residual = y - lam * x
    r2 = 1.0 - float(np.sum(residual ** 2)) / float(np.sum(y ** 2)) if float(np.sum(y ** 2)) > 0 else 0.0
    se = math.sqrt(float(np.sum(residual ** 2)) / max(1, len(dp) - 2) / denom)
    return result_envelope(
        "kyle_lambda",
        {
            "lambda": lam,
            "intercept": float(np.mean(dp) - lam * np.mean(q)),
            "r_squared": r2,
            "t_stat": lam / se if se > 0 else None,
            "observations": len(dp),
            "fingerprint": __import__("hashlib").sha256(np.asarray([dp, q], dtype=float).tobytes()).hexdigest(),
            "limitations": ["Linear single-period impact estimate; requires signed order flow from a verified source."],
        },
        inputs={"observations": len(dp)},
    )


def square_root_impact(
    *,
    order_shares: float,
    average_daily_volume: float,
    daily_volatility: float,
    price: float | None = None,
    coefficient: float = 1.0,
) -> dict[str, Any]:
    """Square-root market impact law: impact ∝ sigma * sqrt(participation)."""
    for name, value in (("order_shares", order_shares), ("average_daily_volume", average_daily_volume), ("daily_volatility", daily_volatility)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise QuantResearchError(f"{name} must be positive and finite")
    if isinstance(coefficient, bool) or not isinstance(coefficient, (int, float)) or not math.isfinite(coefficient) or coefficient <= 0 or coefficient > 1e12:
        raise QuantResearchError("coefficient must be positive, finite and at most 1e12")
    if price is not None and (isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price) or price <= 0):
        raise QuantResearchError("price must be positive and finite when supplied")
    participation = order_shares / average_daily_volume
    relative_impact = coefficient * daily_volatility * math.sqrt(participation)
    absolute_impact = relative_impact * price if price is not None else None
    if not (math.isfinite(participation) and math.isfinite(relative_impact)
            and (absolute_impact is None or math.isfinite(absolute_impact))):
        raise QuantResearchError("square-root impact overflow for supplied parameters")
    participation_sensitivity = [
        {"participation_rate": p, "relative_impact_bps": coefficient * daily_volatility * math.sqrt(p) * 10_000.0}
        for p in (0.001, 0.01, 0.05, 0.10, 0.25)
    ]
    return result_envelope(
        "square_root_impact",
        {
            "assumptions": ["Empirical square-root scaling in participation rate; coefficient requires venue-specific calibration."],
            "participation_sensitivity": participation_sensitivity,
            "participation_rate": participation,
            "relative_impact": relative_impact,
            "relative_impact_bps": relative_impact * 10_000.0,
            "absolute_impact": absolute_impact,
            "limitations": ["Empirical square-root scaling; coefficient must be calibrated to a verified venue/dataset."],
        },
        inputs={"order_shares": order_shares, "average_daily_volume": average_daily_volume,
                "daily_volatility": daily_volatility, "price": price, "coefficient": coefficient},
    )


def glosten_milgrom(
    *,
    prob_informed: float,
    low_value: float,
    high_value: float,
    informed_trade_prob: float = 0.5,
) -> dict[str, Any]:
    """Bayesian specialist bid/ask from a one-period Glosten-Milgrom model."""
    if (isinstance(prob_informed, bool) or not isinstance(prob_informed, (int, float)) or not math.isfinite(prob_informed) or not 0 <= prob_informed <= 1):
        raise QuantResearchError("prob_informed must be between 0 and 1")
    if (isinstance(informed_trade_prob, bool) or not isinstance(informed_trade_prob, (int, float)) or not math.isfinite(informed_trade_prob) or not 0 <= informed_trade_prob <= 1):
        raise QuantResearchError("informed_trade_prob must be between 0 and 1")
    if (isinstance(low_value, bool) or isinstance(high_value, bool)
            or not isinstance(low_value, (int, float)) or not isinstance(high_value, (int, float))
            or not math.isfinite(low_value) or not math.isfinite(high_value) or not 0 < low_value < high_value):
        raise QuantResearchError("require 0 < low_value < high_value")
    p_inf_sell = prob_informed * informed_trade_prob
    p_uninf_sell = (1.0 - prob_informed) * 0.5
    p_sell = p_inf_sell + p_uninf_sell
    bid = (p_inf_sell * low_value + p_uninf_sell * (low_value + high_value) / 2.0) / p_sell if p_sell > 0 else low_value
    p_inf_buy = prob_informed * (1.0 - informed_trade_prob)
    p_uninf_buy = (1.0 - prob_informed) * 0.5
    p_buy = p_inf_buy + p_uninf_buy
    ask = (p_inf_buy * high_value + p_uninf_buy * (low_value + high_value) / 2.0) / p_buy if p_buy > 0 else high_value
    return result_envelope(
        "glosten_milgrom",
        {
            "assumptions": ["Two fundamental values", "Bayesian specialist", "Single trade and one-period horizon"],
            "bid": bid, "ask": ask, "spread": ask - bid,
            "unconditional_mid": (low_value + high_value) / 2.0,
            "limitations": ["Single-period two-value toy model; not an observed order book or quote."],
        },
        inputs={"prob_informed": prob_informed, "low_value": low_value, "high_value": high_value,
                "informed_trade_prob": informed_trade_prob},
    )


def roll_model(prices: Any) -> dict[str, Any]:
    """Roll (1984) implied effective spread from negative autocovariance of price changes."""
    p = as_1d_array(prices, "prices", min_length=8)
    dp = np.diff(p)
    if len(dp) < 6:
        raise QuantResearchError("need at least 7 prices for Roll autocovariance")
    cov = float(np.mean((dp[1:] - dp[1:].mean()) * (dp[:-1] - dp[:-1].mean())))
    if cov >= 0:
        return result_envelope(
            "roll_model",
            {"available": False, "autocovariance": cov, "implied_spread": None,
             "reason": "non-negative lag-1 autocovariance; Roll spread cannot be identified"},
            inputs={"observations": len(p)},
        )
    spread = 2.0 * math.sqrt(-cov)
    return result_envelope(
        "roll_model",
        {"available": True, "autocovariance": cov, "implied_spread": spread,
         "implied_half_spread": spread / 2.0, "observations": len(p),
         "limitations": ["Assumes constant spread and no inventory/order-processing components."]},
        inputs={"observations": len(p)},
    )


def order_book_imbalance(bids: Any, asks: Any) -> dict[str, Any]:
    """Order-book imbalance on verified caller-supplied L2 rows [price, size]."""
    def parse(rows: Any, label: str) -> list[tuple[float, float]]:
        if not isinstance(rows, (list, tuple)):
            raise QuantResearchError(f"{label} must be a list of [price, size] rows")
        out = []
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) < 2:
                raise QuantResearchError(f"{label} rows must have price and size")
            if isinstance(row[0], bool) or isinstance(row[1], bool):
                raise QuantResearchError(f"{label} contains invalid price/size")
            try:
                price, size = float(row[0]), float(row[1])
            except (TypeError, ValueError, OverflowError):
                raise QuantResearchError(f"{label} contains invalid price/size") from None
            if not (math.isfinite(price) and math.isfinite(size)) or price <= 0 or size < 0:
                raise QuantResearchError(f"{label} contains invalid price/size")
            out.append((price, size))
        return out

    bid_rows, ask_rows = parse(bids, "bids"), parse(asks, "asks")
    if not bid_rows or not ask_rows:
        raise QuantResearchError("both bids and asks are required")
    bid_qty = sum(size for _, size in bid_rows)
    ask_qty = sum(size for _, size in ask_rows)
    best_bid = max(price for price, _ in bid_rows)
    best_ask = min(price for price, _ in ask_rows)
    if best_bid >= best_ask:
        raise QuantResearchError("crossed book rejected")
    total = bid_qty + ask_qty
    imbalance = (bid_qty - ask_qty) / total if total > 0 else 0.0
    return result_envelope(
        "order_book_imbalance",
        {
            "best_bid": best_bid, "best_ask": best_ask, "spread": best_ask - best_bid,
            "bid_quantity": bid_qty, "ask_quantity": ask_qty,
            "imbalance": imbalance,
            "status": "VERIFIED_CALLER_SUPPLIED_L2" if total > 0 else "EMPTY_BOOK",
            "limitations": ["Descriptive snapshot; no execution or liquidity guarantee."],
        },
        inputs={"bid_levels": len(bid_rows), "ask_levels": len(ask_rows)},
    )
