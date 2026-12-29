"""Reproducible stochastic-process simulations and diagnostics (educational)."""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .foundation import QuantResearchError, as_1d_array, result_envelope


def _sim_config(steps: int, paths: int, seed: int | None, *, parts: tuple[Any, ...]) -> tuple[int, int, int]:
    if isinstance(steps, bool) or not isinstance(steps, int) or not 2 <= steps <= 20000:
        raise QuantResearchError("steps must be an integer between 2 and 20000")
    if isinstance(paths, bool) or not isinstance(paths, int) or not 1 <= paths <= 2000:
        raise QuantResearchError("paths must be an integer between 1 and 2000")
    if seed is None:
        seed = 202712
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise QuantResearchError("seed must be an integer between 0 and 2**32-1")
    return steps, paths, seed


def _require_finite(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise QuantResearchError(f"{name} must be finite")
    return float(value)


def _require_horizon(horizon: Any) -> float:
    horizon = _require_finite("horizon", horizon)
    if not 0 < horizon <= 100:
        raise QuantResearchError("horizon must be finite and between 0 and 100 years")
    return horizon


def _summary(paths: np.ndarray, dt: float) -> dict[str, Any]:
    if not np.all(np.isfinite(paths)):
        raise QuantResearchError("simulation overflowed to non-finite values for supplied parameters")
    changes = np.diff(paths, axis=1)
    return {
        "mean_terminal": float(np.mean(paths[:, -1])),
        "std_terminal": float(np.std(paths[:, -1], ddof=1)) if paths.shape[0] > 1 else 0.0,
        "mean_path": paths.mean(axis=0).tolist(),
        "annualized_increment_mean": float(np.mean(changes) / dt) if dt > 0 else None,
        "annualized_increment_std": float(np.std(changes, ddof=1) / math.sqrt(dt)) if dt > 0 and changes.size > 1 else None,
        "final_sample": paths[0].tolist(),
    }


def brownian_motion(
    *,
    initial: float = 0.0,
    drift: float = 0.0,
    volatility: float = 1.0,
    horizon: float = 1.0,
    steps: int = 252,
    paths: int = 1,
    seed: int | None = None,
) -> dict[str, Any]:
    steps, paths, seed = _sim_config(steps, paths, seed, parts=("bm", initial, drift, volatility, horizon))
    initial = _require_finite("initial", initial)
    drift = _require_finite("drift", drift)
    volatility = _require_finite("volatility", volatility)
    horizon = _require_horizon(horizon)
    if abs(initial) > 1e15 or abs(drift) > 1e4 or volatility < 0 or volatility > 1e4:
        raise QuantResearchError("volatility must be between 0 and 10000; drift/initial out of supported range")
    dt = horizon / steps
    rng = np.random.default_rng(seed)
    increments = drift * dt + volatility * math.sqrt(dt) * rng.standard_normal((paths, steps))
    out = np.concatenate([np.full((paths, 1), float(initial)), initial + np.cumsum(increments, axis=1)], axis=1)
    return result_envelope("brownian_motion", {
        "definition": "dX = mu dt + sigma dW",
        "parameters": {"initial": initial, "drift": drift, "volatility": volatility, "horizon": horizon},
        "seed": seed, "dt": dt, **_summary(out, dt),
        "limitations": ["Unbounded; may take negative values. Educational simulation only."],
    }, inputs={"steps": steps, "paths": paths, "seed": seed})


def geometric_brownian_motion(
    *,
    initial: float = 100.0,
    drift: float = 0.05,
    volatility: float = 0.2,
    horizon: float = 1.0,
    steps: int = 252,
    paths: int = 1,
    seed: int | None = None,
) -> dict[str, Any]:
    steps, paths, seed = _sim_config(steps, paths, seed, parts=("gbm", initial, drift, volatility, horizon))
    initial = _require_finite("initial", initial)
    drift = _require_finite("drift", drift)
    volatility = _require_finite("volatility", volatility)
    horizon = _require_horizon(horizon)
    if initial <= 0 or initial > 1e15:
        raise QuantResearchError("initial must be positive and at most 1e15")
    if volatility < 0 or volatility > 1e4 or abs(drift) > 1e4:
        raise QuantResearchError("volatility must be between 0 and 10000; drift out of supported range")
    if drift * horizon > 700:
        raise QuantResearchError("drift*horizon exceeds supported range (theoretical mean overflow)")
    dt = horizon / steps
    rng = np.random.default_rng(seed)
    log_inc = (drift - 0.5 * volatility ** 2) * dt + volatility * math.sqrt(dt) * rng.standard_normal((paths, steps))
    out = np.concatenate([np.full((paths, 1), float(initial)), initial * np.exp(np.cumsum(log_inc, axis=1))], axis=1)
    theoretical_mean = initial * math.exp(drift * horizon)
    return result_envelope("geometric_brownian_motion", {
        "definition": "dS = mu S dt + sigma S dW",
        "parameters": {"initial": initial, "drift": drift, "volatility": volatility, "horizon": horizon},
        "seed": seed, "dt": dt, "theoretical_terminal_mean": theoretical_mean,
        "monte_carlo_convergence_error": float(abs(np.mean(out[:, -1]) - theoretical_mean)),
        **_summary(out, dt),
        "limitations": ["Constant volatility; no jumps, dividends or market microstructure. Simulation only."],
    }, inputs={"steps": steps, "paths": paths, "seed": seed})


def ornstein_uhlenbeck_process(
    *,
    initial: float = 0.0,
    kappa: float = 2.0,
    theta: float = 0.0,
    sigma: float = 0.5,
    horizon: float = 1.0,
    steps: int = 252,
    paths: int = 1,
    seed: int | None = None,
) -> dict[str, Any]:
    steps, paths, seed = _sim_config(steps, paths, seed, parts=("ou", initial, kappa, theta, sigma, horizon))
    initial = _require_finite("initial", initial)
    kappa = _require_finite("kappa", kappa)
    theta = _require_finite("theta", theta)
    sigma = _require_finite("sigma", sigma)
    horizon = _require_horizon(horizon)
    if not 1e-6 <= kappa <= 1e6:
        raise QuantResearchError("kappa must be between 1e-6 and 1e6")
    if sigma < 0 or sigma > 1e4 or abs(initial) > 1e15 or abs(theta) > 1e15:
        raise QuantResearchError("sigma must be between 0 and 10000; initial/theta out of supported range")
    dt = horizon / steps
    decay = math.exp(-kappa * dt)
    noise_scale = sigma * math.sqrt((1.0 - decay ** 2) / (2.0 * kappa))
    rng = np.random.default_rng(seed)
    out = np.empty((paths, steps + 1))
    out[:, 0] = initial
    for i in range(steps):
        out[:, i + 1] = theta + (out[:, i] - theta) * decay + noise_scale * rng.standard_normal(paths)
    return result_envelope("ornstein_uhlenbeck_process", {
        "definition": "dX = kappa (theta - X) dt + sigma dW",
        "parameters": {"initial": initial, "kappa": kappa, "theta": theta, "sigma": sigma, "horizon": horizon},
        "half_life": math.log(2.0) / kappa,
        "stationary_variance": sigma ** 2 / (2.0 * kappa),
        "seed": seed, "dt": dt, **_summary(out, dt),
        "limitations": ["Exact discretization for constant parameters; Gaussian stationary distribution."],
    }, inputs={"steps": steps, "paths": paths, "seed": seed})


def cox_ingersoll_ross_process(
    *,
    initial: float = 0.05,
    kappa: float = 1.5,
    theta: float = 0.05,
    sigma: float = 0.15,
    horizon: float = 1.0,
    steps: int = 252,
    paths: int = 1,
    seed: int | None = None,
) -> dict[str, Any]:
    steps, paths, seed = _sim_config(steps, paths, seed, parts=("cir", initial, kappa, theta, sigma, horizon))
    horizon = _require_horizon(horizon)
    for name, value in (("initial", initial), ("kappa", kappa), ("theta", theta), ("sigma", sigma)):
        _require_finite(name, value)
        if value <= 0:
            raise QuantResearchError(f"{name} must be positive")
    if initial > 1e6 or theta > 1e6 or not 1e-6 <= kappa <= 1e6 or not 1e-6 <= sigma <= 1e4:
        raise QuantResearchError("CIR parameters out of supported range (initial/theta<=1e6, 1e-6<=kappa<=1e6, 1e-6<=sigma<=10000)")
    dt = horizon / steps
    decay = math.exp(-kappa * dt)
    rng = np.random.default_rng(seed)
    out = np.empty((paths, steps + 1))
    out[:, 0] = initial
    if sigma > 0:
        # Exact CIR transition: non-central chi-square (positivity-preserving
        # even when the Feller condition does not hold).
        c = 4.0 * kappa / (sigma ** 2 * (1.0 - decay))
        df = 4.0 * kappa * theta / (sigma ** 2)
        for i in range(steps):
            nc = c * decay * out[:, i]
            out[:, i + 1] = rng.noncentral_chisquare(df, nc) / c
        scheme = "exact_noncentral_chi_square"
    else:
        for i in range(steps):
            out[:, i + 1] = theta + (out[:, i] - theta) * decay
        scheme = "deterministic_ode"
    return result_envelope("cox_ingersoll_ross_process", {
        "definition": "dr = kappa (theta - r) dt + sigma sqrt(r) dW",
        "parameters": {"initial": initial, "kappa": kappa, "theta": theta, "sigma": sigma, "horizon": horizon},
        "feller_condition_satisfied": sigma ** 2 <= 2 * kappa * theta,
        "scheme": scheme,
        "theoretical_terminal_mean": theta + (initial - theta) * math.exp(-kappa * horizon),
        "seed": seed, "dt": dt, **_summary(out, dt),
        "limitations": ["Exact non-central chi-square transition under constant parameters; no calibration or market data."],
    }, inputs={"steps": steps, "paths": paths, "seed": seed})


def heston_model(
    *,
    initial: float = 100.0,
    v0: float = 0.04,
    kappa: float = 2.0,
    theta: float = 0.04,
    vol_of_vol: float = 0.3,
    rho: float = -0.7,
    drift: float = 0.05,
    horizon: float = 1.0,
    steps: int = 252,
    paths: int = 1,
    seed: int | None = None,
) -> dict[str, Any]:
    steps, paths, seed = _sim_config(steps, paths, seed, parts=("heston", initial, v0, kappa, theta, vol_of_vol, rho))
    initial = _require_finite("initial", initial)
    v0 = _require_finite("v0", v0)
    kappa = _require_finite("kappa", kappa)
    theta = _require_finite("theta", theta)
    vol_of_vol = _require_finite("vol_of_vol", vol_of_vol)
    rho = _require_finite("rho", rho)
    drift = _require_finite("drift", drift)
    horizon = _require_horizon(horizon)
    if initial <= 0 or initial > 1e15 or v0 <= 0 or v0 > 100:
        raise QuantResearchError("initial and v0 must be positive and within supported bounds")
    if not -1 < rho < 1 or not 0 < vol_of_vol <= 1e4:
        raise QuantResearchError("rho must be in (-1, 1) and vol_of_vol positive and at most 10000")
    if not 0 < kappa <= 1e6 or not 0 <= theta <= 100:
        raise QuantResearchError("kappa/theta out of supported range")
    dt = horizon / steps
    rng = np.random.default_rng(seed)
    s = np.full(paths, float(initial))
    v = np.full(paths, float(v0))
    out_s = np.empty((paths, steps + 1))
    out_v = np.empty((paths, steps + 1))
    out_s[:, 0], out_v[:, 0] = s, v
    for i in range(steps):
        z1 = rng.standard_normal(paths)
        z2 = rho * z1 + math.sqrt(1.0 - rho ** 2) * rng.standard_normal(paths)
        v = np.maximum(v + kappa * (theta - v) * dt + vol_of_vol * np.sqrt(np.maximum(v, 0.0)) * math.sqrt(dt) * z2, 0.0)
        s = s * np.exp((drift - 0.5 * v) * dt + np.sqrt(v) * math.sqrt(dt) * z1)
        out_s[:, i + 1], out_v[:, i + 1] = s, v
    return result_envelope("heston_model", {
        "definition": "dS = mu S dt + sqrt(v) S dW1; dv = kappa(theta-v)dt + xi sqrt(v) dW2; corr(dW1,dW2)=rho",
        "parameters": {"initial": initial, "v0": v0, "kappa": kappa, "theta": theta, "vol_of_vol": vol_of_vol, "rho": rho, "drift": drift, "horizon": horizon},
        "seed": seed, "dt": dt, "price_paths": _summary(out_s, dt), "variance_paths": _summary(out_v, dt),
        "limitations": ["Full-truncation Euler scheme can bias variance near zero; calibration is not performed."],
    }, inputs={"steps": steps, "paths": paths, "seed": seed})


def merton_jump_diffusion(
    *,
    initial: float = 100.0,
    drift: float = 0.05,
    volatility: float = 0.2,
    jump_intensity: float = 0.5,
    jump_mean: float = -0.02,
    jump_std: float = 0.05,
    horizon: float = 1.0,
    steps: int = 252,
    paths: int = 1,
    seed: int | None = None,
) -> dict[str, Any]:
    steps, paths, seed = _sim_config(steps, paths, seed, parts=("merton", initial, drift, volatility, jump_intensity, jump_mean, jump_std))
    initial = _require_finite("initial", initial)
    drift = _require_finite("drift", drift)
    volatility = _require_finite("volatility", volatility)
    jump_intensity = _require_finite("jump_intensity", jump_intensity)
    jump_mean = _require_finite("jump_mean", jump_mean)
    jump_std = _require_finite("jump_std", jump_std)
    horizon = _require_horizon(horizon)
    if initial <= 0 or initial > 1e15 or volatility < 0 or volatility > 1e4:
        raise QuantResearchError("initial must be positive and volatility between 0 and 10000")
    if jump_intensity < 0 or jump_intensity > 1e4 or jump_std < 0 or jump_std > 10 or not -100 <= jump_mean <= 100:
        raise QuantResearchError("jump_intensity/jump_std/jump_mean out of supported range")
    if jump_mean + 0.5 * jump_std ** 2 > 700 or drift * horizon > 700:
        raise QuantResearchError("merton jump/drift parameters exceed supported range (compensation overflow)")
    dt = horizon / steps
    rng = np.random.default_rng(seed)
    compensation = jump_intensity * (math.exp(jump_mean + 0.5 * jump_std ** 2) - 1.0)
    out = np.empty((paths, steps + 1))
    out[:, 0] = initial
    jump_counts = np.zeros((paths, steps), dtype=int)
    for i in range(steps):
        jumps = rng.poisson(jump_intensity * dt, paths)
        jump_sizes = rng.normal(jump_mean, jump_std, paths) * jumps
        log_inc = (drift - compensation - 0.5 * volatility ** 2) * dt + volatility * math.sqrt(dt) * rng.standard_normal(paths) + jump_sizes
        out[:, i + 1] = out[:, i] * np.exp(log_inc)
        jump_counts[:, i] = jumps
    return result_envelope("merton_jump_diffusion", {
        "definition": "dS/S = (mu - lambda k) dt + sigma dW + (J-1) dN; compensated jumps",
        "parameters": {"initial": initial, "drift": drift, "volatility": volatility, "jump_intensity": jump_intensity, "jump_mean": jump_mean, "jump_std": jump_std, "horizon": horizon},
        "seed": seed, "dt": dt, "total_jumps": int(np.sum(jump_counts)), **_summary(out, dt),
        "limitations": ["Normally distributed log-jumps; risk-neutral compensation uses the Poisson intensity."],
    }, inputs={"steps": steps, "paths": paths, "seed": seed})


def estimate_diffusion_parameters(series: Any, *, dt: float = 1.0 / 252.0, model: str = "gbm") -> dict[str, Any]:
    """Estimate drift/diffusion or OU parameters from a caller-supplied series."""
    x = as_1d_array(series, "series", min_length=10)
    if isinstance(dt, bool) or not isinstance(dt, (int, float)) or not math.isfinite(dt) or not 0 < dt <= 366:
        raise QuantResearchError("dt must be finite and between 0 and 366")
    if model == "gbm":
        if np.any(x <= 0):
            raise QuantResearchError("gbm estimation requires strictly positive prices")
        log_r = np.diff(np.log(x))
        mu = float(np.mean(log_r) / dt + 0.5 * float(np.var(log_r, ddof=1)) / dt)
        sigma = float(np.std(log_r, ddof=1) / math.sqrt(dt))
        return result_envelope("estimate_gbm", {"drift": mu, "volatility": sigma, "observations": len(x), "dt": dt}, inputs={"model": model})
    if model == "ou":
        if float(np.var(x[:-1])) <= 0:
            raise QuantResearchError("series has zero variance; AR(1) estimation is not identified")
        slope, intercept = np.polyfit(x[:-1], x[1:], 1)
        if not 0 < slope < 1:
            raise QuantResearchError("series does not show mean-reverting AR(1) slope in (0, 1)")
        kappa = -math.log(slope) / dt
        theta = intercept / (1.0 - slope)
        resid = x[1:] - (intercept + slope * x[:-1])
        sigma_eps = float(np.std(resid, ddof=2))
        sigma = sigma_eps * math.sqrt(2.0 * kappa / (1.0 - slope ** 2))
        return result_envelope("estimate_ou", {"kappa": kappa, "theta": theta, "sigma": sigma, "half_life": math.log(2.0) / kappa, "observations": len(x), "dt": dt}, inputs={"model": model})
    if model == "cir":
        if np.any(x <= 0):
            raise QuantResearchError("cir estimation requires strictly positive levels")
        if float(np.var(x[:-1])) <= 0:
            raise QuantResearchError("series has zero variance; AR(1) estimation is not identified")
        slope, intercept = np.polyfit(x[:-1], x[1:], 1)
        if not 0 < slope < 1:
            raise QuantResearchError("series does not show mean-reverting AR(1) slope in (0, 1)")
        kappa = -math.log(slope) / dt
        theta = intercept / (1.0 - slope)
        resid = x[1:] - (intercept + slope * x[:-1])
        sigma = float(np.sqrt(np.mean(resid ** 2 / np.maximum(x[:-1], 1e-12)) / dt))
        return result_envelope("estimate_cir", {"kappa": kappa, "theta": theta, "sigma": sigma, "observations": len(x), "dt": dt}, inputs={"model": model})
    raise QuantResearchError("model must be one of gbm, ou, cir")
