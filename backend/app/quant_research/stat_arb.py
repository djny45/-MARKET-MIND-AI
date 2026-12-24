"""Statistical arbitrage research toolkit (pure numpy, educational only).

All outputs are descriptive research results on caller-supplied series. No
order, execution, broker or live-signal path exists here.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .foundation import (
    QuantResearchError,
    as_1d_array,
    as_matrix,
    dataset_fingerprint,
    reproducible_seed,
    result_envelope,
)


def normal_tail_p_values(scores: Any) -> list[float]:
    """Two-sided standard-normal tail p-values for normalized deviation scores."""
    arr = as_1d_array(scores, "scores", min_length=1)
    return [float(math.erfc(abs(value) / math.sqrt(2.0))) for value in arr]


def benjamini_hochberg_fdr(p_values: list[float], *, alpha: float = 0.05) -> dict[str, Any]:
    """Benjamini-Hochberg false-discovery control across simultaneous tests."""
    if not isinstance(alpha, (int, float)) or not 0 < alpha < 1:
        raise QuantResearchError("alpha must be between 0 and 1")
    if not p_values:
        return {"q_values": [], "discoveries": 0, "alpha": alpha}
    arr = np.asarray(p_values, dtype=float)
    if arr.ndim != 1 or np.any(arr < 0) or np.any(arr > 1) or not np.all(np.isfinite(arr)):
        raise QuantResearchError("p_values must be finite numbers between 0 and 1")
    n = arr.size
    order = np.argsort(arr)
    ranked = arr[order]
    q_ranked = np.minimum.accumulate((ranked * n / np.arange(1, n + 1))[::-1])[::-1]
    q = np.empty(n)
    q[order] = np.clip(q_ranked, 0.0, 1.0)
    discoveries = int(np.sum(q <= alpha))
    return {
        "q_values": q.tolist(),
        "discoveries": discoveries,
        "alpha": alpha,
        "method": "benjamini_hochberg",
        "limitations": ["Assumes independent or positively dependent test statistics; normal-tail p-values are model-based."],
    }


def pca_residual_portfolio(
    returns: Any,
    *,
    n_components: int = 1,
    window: int | None = None,
) -> dict[str, Any]:
    """PCA factor exposure, eigenportfolios and residual returns.

    `returns` has shape (observations, symbols). Rows are aligned period returns
    (simple or log, as supplied). Resampling/refitting is performed with an
    optional rolling window; the returned `diagnostics` include explained
    variance, reconstruction R² and residual orthogonality.
    """
    x = as_matrix(returns, "returns", min_rows=5, min_cols=2)
    n_obs, n_assets = x.shape
    if isinstance(n_components, bool) or not isinstance(n_components, int) or not 1 <= n_components < n_assets:
        raise QuantResearchError("n_components must be an integer between 1 and n_symbols-1")
    if window is not None:
        if isinstance(window, bool) or not isinstance(window, int) or not n_components + 3 <= window <= n_obs:
            raise QuantResearchError("window must fit the component count and observation count")

    def fit_block(block: np.ndarray) -> dict[str, Any]:
        centered = block - block.mean(axis=0)
        cov = centered.T @ centered / (block.shape[0] - 1)
        eigenvalues, eigenvectors = np.linalg.eigh(cov)
        order = np.argsort(eigenvalues)[::-1]
        eigenvalues = np.maximum(eigenvalues[order], 0.0)
        eigenvectors = eigenvectors[:, order]
        total = float(eigenvalues.sum())
        if total <= 0 or not math.isfinite(total):
            raise QuantResearchError("zero-variance or non-finite returns cannot be decomposed")
        condition = float(eigenvalues[0] / max(eigenvalues[-1], 1e-15))
        if condition > 1e12:
            raise QuantResearchError("covariance matrix is numerically ill-conditioned")
        loadings = eigenvectors[:, :n_components]
        scores = centered @ loadings
        # OLS factor exposure betas per asset: returns = scores @ betas.T + residual
        betas = np.linalg.lstsq(scores, centered, rcond=None)[0].T
        residuals = centered - scores @ betas.T
        reconstruction = centered - residuals
        ss_total = float(np.sum(centered ** 2))
        ss_res = float(np.sum(residuals ** 2))
        return {
            "eigenvalues": eigenvalues.tolist(),
            "explained_variance_ratio": (eigenvalues / total).tolist(),
            "eigenportfolio_weights": loadings.tolist(),
            "factor_loadings": betas.tolist(),
            "scores": scores.tolist(),
            "residuals": residuals.tolist(),
            "diagnostics": {
                "covariance_condition_number": condition,
                "reconstruction_r2": 1.0 - ss_res / ss_total if ss_total > 0 else 0.0,
                "residual_mean_abs": float(np.mean(np.abs(residuals))),
                "residual_std": float(np.std(residuals, ddof=1)),
                "score_residual_correlation_max": float(
                    np.max(np.abs(np.corrcoef(scores.T, residuals.T)[:n_components, n_components:]))
                ) if n_assets > n_components else 0.0,
            },
        }

    active = x if window is None else x[-window:]
    fit = fit_block(active)
    rolling = None
    if window is not None:
        rolling = []
        for end in range(window, n_obs + 1):
            block_fit = fit_block(x[end - window:end])
            rolling.append({
                "window_end": end,
                "explained_variance_ratio": block_fit["explained_variance_ratio"][:n_components],
                "residual_std": block_fit["diagnostics"]["residual_std"],
                "eigenportfolio_weights": block_fit["eigenportfolio_weights"],
            })
    return result_envelope(
        "pca_residual_portfolio",
        {
            "observations": n_obs,
            "symbols": n_assets,
            "n_components": n_components,
            "window": window,
            "fingerprint": dataset_fingerprint(x),
            **fit,
            "rolling_refits": rolling,
            "limitations": [
                "Linear factor model on caller-supplied returns; no risk-free or transaction-cost model.",
                "Eigenvector signs are arbitrary; exposures and residuals are invariant to sign flips.",
                "PCA factors are statistical, not identified economic factors.",
            ],
        },
        inputs={"n_components": n_components, "window": window},
    )


# Approximate Johansen 95% critical values for trace/max-eigen rank tests.
# Documented as approximate small-sample research thresholds, not exchange-calibrated.
_JOHANSEN_95_TRACE = {
    2: [15.34, 3.84],
    3: [29.68, 15.34, 3.84],
    4: [47.21, 29.68, 15.34, 3.84],
    5: [68.52, 47.21, 29.68, 15.34, 3.84],
}
_JOHANSEN_95_MAX_EIG = {
    2: [14.07, 3.84],
    3: [27.48, 14.07, 3.84],
    4: [40.96, 27.48, 14.07, 3.84],
    5: [54.06, 40.96, 27.48, 14.07, 3.84],
}


def johansen_cointegration(
    prices: Any,
    *,
    lags: int = 1,
    detrend: bool = True,
    rolling_window: int | None = None,
) -> dict[str, Any]:
    """Johansen trace and max-eigenvalue cointegration rank test (VAR(1)+)."""
    y = as_matrix(prices, "prices", min_rows=15, min_cols=2)
    if np.any(y <= 0):
        raise QuantResearchError("prices must be strictly positive")
    if isinstance(lags, bool) or not isinstance(lags, int) or not 1 <= lags <= 4:
        raise QuantResearchError("lags must be an integer between 1 and 4")
    if not isinstance(detrend, bool):
        raise QuantResearchError("detrend must be a boolean")
    if float(np.min(np.var(y, axis=0))) <= 0:
        raise QuantResearchError("prices have a zero-variance column; cointegration is not identified")
    if rolling_window is not None and (isinstance(rolling_window, bool) or not isinstance(rolling_window, int)
                                       or not 2 * lags + 12 <= rolling_window <= y.shape[0]):
        raise QuantResearchError("rolling_window does not fit the sample")

    def fit_block(block: np.ndarray) -> dict[str, Any]:
        dy = np.diff(block, axis=0)
        t = dy.shape[0] - lags
        if t < 8:
            raise QuantResearchError("insufficient observations for Johansen estimation")
        r0 = dy[lags:]
        r1 = block[lags:-1]
        # Deterministic intercept + lagged differences as nuisance regressors.
        nuisance = [np.ones((t, 1))] if detrend else []
        for lag in range(1, lags + 1):
            nuisance.append(dy[lags - lag:lags - lag + t])
        z = np.hstack(nuisance)
        qr, _ = np.linalg.qr(z)
        r0 = r0 - qr @ (qr.T @ r0)
        r1 = r1 - qr @ (qr.T @ r1)
        s00 = r0.T @ r0 / t
        s01 = r0.T @ r1 / t
        s11 = r1.T @ r1 / t
        # Canonical-correlation generalized eigenproblem:
        # eigenvalues of S11^{-1} S10 S00^{-1} S01 via Cholesky factors.
        eye = np.eye(block.shape[1])
        l0 = np.linalg.cholesky(s00 + 1e-10 * eye)
        l1 = np.linalg.cholesky(s11 + 1e-10 * eye)
        a = np.linalg.solve(l0, s01) @ np.linalg.inv(l1.T)
        eigenvalues, vecs = np.linalg.eigh(a.T @ a)
        order = np.argsort(eigenvalues)[::-1]
        eigenvalues = np.clip(eigenvalues[order], 0.0, 0.999999)
        vecs = vecs[:, order]
        # Johansen trace statistic for H0: rank <= k uses the tail eigenvalues k..n-1.
        trace = [float(-t * np.sum(np.log(1.0 - eigenvalues[k:]))) for k in range(len(eigenvalues))]
        max_eig = [float(-t * np.log(1.0 - eigenvalues[k])) for k in range(len(eigenvalues))]
        crit_trace = _JOHANSEN_95_TRACE.get(block.shape[1], [3.84] * block.shape[1])
        crit_max = _JOHANSEN_95_MAX_EIG.get(block.shape[1], [3.84] * block.shape[1])
        rank_trace = sum(1 for k, value in enumerate(trace) if value > crit_trace[k])
        rank_max = sum(1 for k, value in enumerate(max_eig) if value > crit_max[k])
        hedge = np.real(np.linalg.solve(l1.T, vecs[:, 0]))
        if abs(hedge[0]) > 1e-12:
            hedge = hedge / hedge[0]
        return {
            "eigenvalues": eigenvalues.tolist(),
            "trace_statistics": trace,
            "max_eigen_statistics": max_eig,
            "critical_values_95": {"trace": crit_trace, "max_eigen": crit_max},
            "rank_trace": rank_trace,
            "rank_max_eigen": rank_max,
            "hedge_vector": hedge.tolist(),
            "rank_stable": rank_trace == rank_max,
        }

    fit = fit_block(y)
    stability = None
    if rolling_window is not None:
        windows = []
        vectors = []
        for end in range(rolling_window, y.shape[0] + 1):
            wfit = fit_block(y[end - rolling_window:end])
            windows.append({"window_end": end, "rank_trace": wfit["rank_trace"], "rank_max_eigen": wfit["rank_max_eigen"]})
            vectors.append(np.asarray(wfit["hedge_vector"], dtype=float))
        angles = []
        for prev, curr in zip(vectors, vectors[1:]):
            denom = float(np.linalg.norm(prev) * np.linalg.norm(curr))
            angles.append(float(np.degrees(np.arccos(np.clip(float(np.dot(prev, curr)) / denom, -1.0, 1.0)))) if denom else None)
        stability = {
            "windows": windows,
            "hedge_vector_rotation_degrees": angles,
            "max_rotation_degrees": max((a for a in angles if a is not None), default=None),
        }
    return result_envelope(
        "johansen_cointegration",
        {
            "observations": y.shape[0],
            "assets": y.shape[1],
            "lags": lags,
            "detrend": detrend,
            "fingerprint": dataset_fingerprint(y),
            **fit,
            "stability": stability,
            "limitations": [
                "Critical values are approximate 95% research thresholds for 2-5 assets.",
                "Cointegration is sensitive to sample window and deterministic trend assumptions.",
                "No broker execution, hedge trading or live signal emission.",
            ],
        },
        inputs={"lags": lags, "detrend": detrend, "rolling_window": rolling_window},
    )


def ou_mean_reversion(spread: Any, *, dt: float = 1.0) -> dict[str, Any]:
    """Ornstein-Uhlenbeck AR(1) estimation, half-life and stationarity diagnostics."""
    x = as_1d_array(spread, "spread", min_length=10)
    if isinstance(dt, bool) or not isinstance(dt, (int, float)) or not math.isfinite(dt) or dt <= 0:
        raise QuantResearchError("dt must be positive")
    prev, curr = x[:-1], x[1:]
    if float(np.var(prev)) <= 0:
        raise QuantResearchError("spread has zero variance; OU AR(1) estimation is not identified")
    slope, intercept = np.polyfit(prev, curr, 1)
    if slope <= 0 or slope >= 1:
        raise QuantResearchError("OU estimation requires a positive mean-reverting slope in (0, 1)")
    residual = curr - (intercept + slope * prev)
    sigma_eps = float(np.std(residual, ddof=2)) if len(residual) > 2 else 0.0
    kappa = -np.log(slope) / dt
    theta = intercept / (1.0 - slope)
    half_life = float(np.log(2.0) / kappa) if kappa > 0 else None
    se_slope = float(np.sqrt(np.sum(residual ** 2) / max(1, len(residual) - 2) / np.sum((prev - prev.mean()) ** 2)))
    t_stat = float((slope - 1.0) / se_slope) if se_slope > 0 else None
    sigma = float(sigma_eps * np.sqrt(2.0 * kappa / (1.0 - slope ** 2))) if kappa > 0 else None
    return result_envelope(
        "ou_mean_reversion",
        {
            "kappa": float(kappa),
            "theta": float(theta),
            "half_life": half_life,
            "sigma": sigma,
            "sigma_innovation": sigma_eps,
            "ar1_slope": float(slope),
            "ar1_intercept": float(intercept),
            "stationarity": {
                "ar1_t_stat": t_stat,
                "mean_reverting_estimate": bool(kappa > 0 and t_stat is not None and t_stat < -2.0),
                "note": "AR(1) t-stat near -2.0 is only a rough unit-root check, not a formal ADF test.",
            },
            "fingerprint": dataset_fingerprint(x),
            "limitations": [
                "Assumes a constant-coefficient AR(1) discretization of a continuous OU process.",
                "Half-life is unreliable when kappa is near zero or the sample is short.",
            ],
        },
        inputs={"dt": dt, "observations": len(x)},
    )


def ou_s_score(spread: Any, *, window: int = 20, thresholds: tuple[float, ...] = (1.0, 1.5, 2.0)) -> dict[str, Any]:
    """Rolling normalized deviation (S-score) and threshold sensitivity research."""
    x = as_1d_array(spread, "spread", min_length=5)
    if isinstance(window, bool) or not isinstance(window, int) or not 3 <= window <= len(x):
        raise QuantResearchError("window must be between 3 and the spread length")
    scores: list[float | None] = []
    for end in range(len(x)):
        if end + 1 < window:
            scores.append(None)
            continue
        block = x[end + 1 - window:end + 1]
        std = float(np.std(block, ddof=1))
        mean = float(np.mean(block))
        scores.append((float(x[end]) - mean) / std if std > 0 else None)
    numeric = np.asarray([v for v in scores if v is not None], dtype=float)
    sensitivity = []
    for threshold in thresholds:
        if not isinstance(threshold, (int, float)) or threshold <= 0:
            raise QuantResearchError("thresholds must be positive")
        sensitivity.append({
            "threshold": float(threshold),
            "observments_in_band": int(np.sum(np.abs(numeric) <= threshold)),
            "upper_crossings": int(np.sum(numeric > threshold)),
            "lower_crossings": int(np.sum(numeric < -threshold)),
        })
    return result_envelope(
        "ou_s_score",
        {
            "window": window,
            "scores": scores,
            "latest_score": scores[-1],
            "score_mean": float(np.mean(numeric)) if numeric.size else None,
            "score_std": float(np.std(numeric, ddof=1)) if numeric.size > 1 else None,
            "threshold_sensitivity": sensitivity,
            "multiple_testing_control": benjamini_hochberg_fdr(normal_tail_p_values(numeric), alpha=0.05),
            "fingerprint": dataset_fingerprint(x),
            "limitations": ["Rolling z-scores are descriptive; threshold crossings are not trading signals."],
        },
        inputs={"window": window, "thresholds": list(thresholds)},
    )


def turnover_penalized_sizing(
    s_scores: Any,
    returns: Any,
    *,
    cost_bps: float = 5.0,
    no_trade_band: float = 0.5,
    max_position: float = 1.0,
    capacity_usd: float = 1_000_000.0,
) -> dict[str, Any]:
    """Transaction-cost-aware research sizing with no-trade bands and capacity."""
    s = as_1d_array(s_scores, "s_scores", min_length=2)
    r = as_1d_array(returns, "returns", min_length=len(s))
    if isinstance(cost_bps, bool) or not isinstance(cost_bps, (int, float)) or not math.isfinite(cost_bps) or cost_bps < 0 or cost_bps > 500:
        raise QuantResearchError("cost_bps must be between 0 and 500")
    if isinstance(no_trade_band, bool) or not isinstance(no_trade_band, (int, float)) or not math.isfinite(no_trade_band) or no_trade_band < 0 or no_trade_band > 5:
        raise QuantResearchError("no_trade_band must be between 0 and 5")
    if isinstance(max_position, bool) or not isinstance(max_position, (int, float)) or not math.isfinite(max_position) or max_position <= 0 or max_position > 10:
        raise QuantResearchError("max_position must be between 0 and 10")
    if isinstance(capacity_usd, bool) or not isinstance(capacity_usd, (int, float)) or not math.isfinite(capacity_usd) or capacity_usd <= 0 or capacity_usd > 1e12:
        raise QuantResearchError("capacity_usd must be finite, positive and at most 1e12")
    target = np.clip(-s / 2.0, -max_position, max_position)
    positions = np.zeros_like(target)
    current = 0.0
    for i, desired in enumerate(target):
        # Sequential decision: keep position inside the no-trade band.
        if abs(desired - current) >= no_trade_band:
            current = float(desired)
        positions[i] = current
    turnover = float(np.sum(np.abs(np.diff(np.concatenate(([0.0], positions))))))
    cost_rate = cost_bps / 10_000.0
    gross = positions * r
    cost = np.abs(np.diff(np.concatenate(([0.0], positions)))) * cost_rate
    net = gross - cost
    sensitivity = []
    for band in (0.0, no_trade_band, max(no_trade_band * 2, 0.5)):
        p = np.zeros_like(target)
        cur = 0.0
        for i, desired in enumerate(target):
            if abs(desired - cur) >= band:
                cur = float(desired)
            p[i] = cur
        to = float(np.sum(np.abs(np.diff(np.concatenate(([0.0], p))))))
        n = p * r - np.abs(np.diff(np.concatenate(([0.0], p)))) * cost_rate
        sensitivity.append({"no_trade_band": band, "turnover": to, "cost_usd": to * cost_rate * capacity_usd, "net_return": float(np.sum(n))})
    cost_sensitivity = []
    for bps in sorted({0.0, max(0.0, cost_bps / 2.0), cost_bps, cost_bps * 2.0}):
        rate = bps / 10_000.0
        net_at_bps = positions * r - np.abs(np.diff(np.concatenate(([0.0], positions)))) * rate
        cost_sensitivity.append({"cost_bps": bps, "cost_usd": turnover * rate * capacity_usd, "net_return": float(np.sum(net_at_bps))})
    return result_envelope(
        "turnover_penalized_sizing",
        {
            "positions": positions.tolist(),
            "turnover": turnover,
            "transaction_cost_rate": cost_rate,
            "transaction_cost_usd": turnover * cost_rate * capacity_usd,
            "gross_return": float(np.sum(gross)),
            "net_return": float(np.sum(net)),
            "capacity_usd": capacity_usd,
            "sensitivity": sensitivity,
            "cost_sensitivity": cost_sensitivity,
            "fingerprint": dataset_fingerprint(s, r),
            "limitations": [
                "Position units are research weights, not order quantities.",
                "Costs are linear in turnover; market impact, borrow and financing are excluded.",
            ],
        },
        inputs={"cost_bps": cost_bps, "no_trade_band": no_trade_band, "max_position": max_position, "capacity_usd": capacity_usd},
    )
