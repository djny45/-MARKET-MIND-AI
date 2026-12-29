"""Rigorous statistical validation for quantitative research residuals/series.

Pure numpy implementation; no scipy/statsmodels dependency. Walk-forward
analysis is reused from ``historical_forecasting`` and multiple-testing control
from ``stat_arb.benjamini_hochberg_fdr``. All outputs are descriptive research
diagnostics, not evidence of tradability or live market behaviour.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

import numpy as np

from .foundation import QuantResearchError, as_1d_array, result_envelope
from .stat_arb import benjamini_hochberg_fdr


def _chi2_sf(x: float, df: int) -> float:
    """Upper tail of chi-square via regularized upper incomplete gamma Q(df/2, x/2)."""
    if x <= 0:
        return 1.0
    a, y = df / 2.0, x / 2.0
    if y < a + 1.0:
        # Series for P(a,y); Q = 1 - P.
        term = 1.0 / a
        total = term
        for n in range(1, 500):
            term *= y / (a + n)
            total += term
            if abs(term) < abs(total) * 1e-12:
                break
        return max(0.0, min(1.0, 1.0 - total * math.exp(-y + a * math.log(y) - math.lgamma(a))))
    # Lentz continued fraction for Q(a,y).
    tiny = 1e-300
    b = y + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / max(b, tiny)
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    return max(0.0, min(1.0, math.exp(-y + a * math.log(y) - math.lgamma(a)) * h))


def _ols(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """OLS with intercept; returns coefficients, residuals, R²."""
    design = np.column_stack([np.ones(x.shape[0]), x])
    beta = np.linalg.lstsq(design, y, rcond=None)[0]
    fitted = design @ beta
    residual = y - fitted
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1.0 - float(np.sum(residual ** 2)) / ss_tot if ss_tot > 1e-18 else 0.0
    return beta, residual, r2


def augmented_dickey_fuller(series: Any, *, max_lags: int = 4) -> dict[str, Any]:
    """Augmented Dickey-Fuller unit-root test with constant (no trend)."""
    x = as_1d_array(series, "series", min_length=20)
    if isinstance(max_lags, bool) or not isinstance(max_lags, int) or not 0 <= max_lags <= 12:
        raise QuantResearchError("max_lags must be an integer between 0 and 12")
    dx = np.diff(x)
    p = min(max_lags, max(0, (x.size - 5) // 2))
    # For t = p+1 .. n-1: Δx_t = c + γ x_{t-1} + Σ φ_i Δx_{t-i}.
    y = dx[p:]
    x_lag = x[p:-1]
    columns = [x_lag] + [dx[p - i:x.size - 1 - i] for i in range(1, p + 1)]
    length = y.size
    design = np.column_stack([np.ones(length)] + [col[:length] for col in columns])
    target = y
    beta = np.linalg.lstsq(design, target, rcond=None)[0]
    resid = target - design @ beta
    n, k = design.shape
    if n <= k or np.sum(resid ** 2) <= 1e-18:
        raise QuantResearchError("ADF regression is degenerate for this series")
    xtx_inv = np.linalg.pinv(design.T @ design)
    se_gamma = math.sqrt(float(xtx_inv[1, 1]) * float(np.sum(resid ** 2)) / (n - k))
    t_stat = float(beta[1] / se_gamma) if se_gamma > 0 else None
    crit = {"1%": -3.43, "5%": -2.86, "10%": -2.57}
    p_approx = 0.5 * math.erfc(-(t_stat - (-1.57)) / math.sqrt(2.0)) if t_stat is not None else None
    return result_envelope("augmented_dickey_fuller", {
        "definition": "Δx_t = c + γ x_{t-1} + Σ φ_i Δx_{t-i} + ε_t; H0: γ = 0 (unit root)",
        "t_statistic": t_stat,
        "critical_values_approx": crit,
        "stationary_at_5": t_stat is not None and t_stat < crit["5%"],
        "p_value_normal_approx": p_approx,
        "lags_used": p,
        "observations": n,
        "limitations": ["Critical values are approximate for constant-only ADF; use exact MacKinnon tables for formal inference."],
    }, inputs={"max_lags": max_lags, "observations": len(x)})


def kpss_stationarity(series: Any, *, lags: int | None = None) -> dict[str, Any]:
    """KPSS stationarity test around a constant with Bartlett kernel."""
    x = as_1d_array(series, "series", min_length=20)
    n = x.size
    if lags is None:
        lags = max(1, int(math.ceil(4.0 * (n / 100.0) ** 0.25)))
    if isinstance(lags, bool) or not isinstance(lags, int) or not 0 <= lags <= n // 4:
        raise QuantResearchError("lags must be between 0 and n/4")
    e = x - x.mean()
    cumulative = np.cumsum(e)
    s2 = float(np.sum(cumulative ** 2) / n)
    gamma0 = float(np.sum(e ** 2) / n)
    long_run = gamma0
    for lag in range(1, lags + 1):
        gamma = float(np.sum(e[lag:] * e[:-lag]) / n)
        long_run += 2.0 * (1.0 - lag / (lags + 1.0)) * gamma
    if long_run <= 1e-18:
        raise QuantResearchError("KPSS long-run variance is non-positive")
    # LM = (1/n²) Σ S_t² / σ²_lr; s2 = (1/n) Σ S_t², so divide by n once more.
    statistic = s2 / (n * long_run)
    crit = {"10%": 0.347, "5%": 0.463, "1%": 0.739}
    return result_envelope("kpss_stationarity", {
        "definition": "LM = n^{-1} Σ S_t² / σ²_lr; H0: level-stationary",
        "statistic": statistic,
        "critical_values_approx": crit,
        "stationary_at_5": statistic < crit["5%"],
        "lags": lags,
        "observations": n,
        "limitations": ["Approximate asymptotic critical values; Bartlett bandwidth chosen heuristically."],
    }, inputs={"lags": lags, "observations": n})


def ljung_box(series: Any, *, lags: int = 10) -> dict[str, Any]:
    """Ljung-Box portmanteau autocorrelation test."""
    x = as_1d_array(series, "series", min_length=20)
    if isinstance(lags, bool) or not isinstance(lags, int) or not 1 <= lags <= min(30, x.size // 4):
        raise QuantResearchError("lags must be between 1 and n/4 (max 30)")
    n = x.size
    centered = x - x.mean()
    denom = float(np.sum(centered ** 2))
    if denom <= 1e-18:
        raise QuantResearchError("zero-variance series has undefined autocorrelation")
    q = 0.0
    for lag in range(1, lags + 1):
        rho = float(np.sum(centered[lag:] * centered[:-lag]) / denom)
        q += rho ** 2 / (n - lag)
    statistic = n * (n + 2) * q
    p_value = _chi2_sf(statistic, lags)
    return result_envelope("ljung_box", {
        "definition": "Q = n(n+2) Σ_{k=1..m} ρ_k² / (n-k); H0: no autocorrelation up to m",
        "statistic": statistic,
        "p_value": p_value,
        "autocorrelation_detected_at_5": p_value < 0.05,
        "lags": lags,
        "observations": n,
        "limitations": ["Asymptotic chi-square approximation; sensitive to lag choice."],
    }, inputs={"lags": lags})


def arch_lm_test(series: Any, *, lags: int = 5) -> dict[str, Any]:
    """Engle ARCH-LM test for conditional heteroskedasticity."""
    x = as_1d_array(series, "series", min_length=30)
    if isinstance(lags, bool) or not isinstance(lags, int) or not 1 <= lags <= min(20, x.size // 5):
        raise QuantResearchError("lags must be between 1 and n/5 (max 20)")
    e2 = (x - x.mean()) ** 2
    y = e2[lags:]
    features = np.column_stack([e2[lags - lag:e2.size - lag] for lag in range(1, lags + 1)])
    _, _, r2 = _ols(features, y)
    statistic = y.size * r2
    p_value = _chi2_sf(statistic, lags)
    return result_envelope("arch_lm_test", {
        "definition": "ε_t² = α_0 + Σ α_i ε_{t-i}² + u_t; LM = n R²; H0: no ARCH effects",
        "statistic": statistic,
        "p_value": p_value,
        "r_squared": r2,
        "heteroskedastic_at_5": p_value < 0.05,
        "lags": lags,
        "observations": y.size,
        "limitations": ["Linear ARCH(1..m) alternative only; does not identify a full GARCH specification."],
    }, inputs={"lags": lags})


def bootstrap_confidence_interval(
    values: Any, *, n_boot: int = 1000, alpha: float = 0.05, seed: int = 202712,
) -> dict[str, Any]:
    """Percentile bootstrap confidence interval for the sample mean."""
    x = as_1d_array(values, "values", min_length=5)
    if isinstance(n_boot, bool) or not isinstance(n_boot, int) or not 50 <= n_boot <= 10_000:
        raise QuantResearchError("n_boot must be between 50 and 10000")
    if not isinstance(alpha, (int, float)) or not 0.001 <= alpha <= 0.5:
        raise QuantResearchError("alpha must be between 0.001 and 0.5")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise QuantResearchError("seed must be an integer between 0 and 2**32-1")
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, x.size, size=(n_boot, x.size))
    means = x[indices].mean(axis=1)
    lo, hi = float(np.percentile(means, 100 * alpha / 2)), float(np.percentile(means, 100 * (1 - alpha / 2)))
    return result_envelope("bootstrap_confidence_interval", {
        "statistic": "mean",
        "estimate": float(np.mean(x)),
        "confidence_level": 1.0 - alpha,
        "lower": lo,
        "upper": hi,
        "bootstrap_samples": n_boot,
        "seed": seed,
        "observations": x.size,
        "limitations": ["IID bootstrap; block bootstrap is required for serially dependent data."],
    }, inputs={"n_boot": n_boot, "alpha": alpha, "seed": seed})


def residual_diagnostics(
    residuals: Any, *, lags: int = 10, arch_lags: int = 5, n_boot: int = 500,
    seed: int = 202712, alpha: float = 0.05,
) -> dict[str, Any]:
    """Combined residual stationarity, dependence, heteroskedasticity and FDR suite."""
    x = as_1d_array(residuals, "residuals", min_length=30)
    adf = augmented_dickey_fuller(x)
    kpss = kpss_stationarity(x)
    lb = ljung_box(x, lags=min(lags, max(1, x.size // 4)))
    lb_sq = ljung_box(x ** 2, lags=min(lags, max(1, x.size // 4)))
    arch = arch_lm_test(x, lags=min(arch_lags, max(1, x.size // 5)))
    boot = bootstrap_confidence_interval(x, n_boot=n_boot, alpha=alpha, seed=seed)
    lb_p = lb["p_value"]
    if lb_p is not None and lb_p < alpha and x.size >= 40:
        block = max(5, min(20, x.size // 10))
        block_means = np.array([np.mean(x[i:i + block]) for i in range(0, x.size - block + 1, block)])
        boot = bootstrap_confidence_interval(block_means, n_boot=n_boot, alpha=alpha, seed=seed)
        boot_method = f"percentile_bootstrap_of_non_overlapping_block_means_block_{block}"
        boot_mean_estimate = float(np.mean(x))
    else:
        boot_method = "iid_percentile_bootstrap"
        boot_mean_estimate = boot["estimate"]
    fdr_tests = [
        {"instrument": "residuals", "test": "adf", "p_value": adf["p_value_normal_approx"],
         "method": "adf_normal_approximation", "approximation": "APPROXIMATE_NORMAL",
         "sample_adequate": x.size >= 30},
        {"instrument": "residuals", "test": "ljung_box", "p_value": lb["p_value"],
         "method": "asymptotic_chi2_approximate", "approximation": "APPROXIMATE_ASYMPTOTIC",
         "sample_adequate": x.size >= 30},
        {"instrument": "residuals", "test": "ljung_box_squared", "p_value": lb_sq["p_value"],
         "method": "asymptotic_chi2_approximate", "approximation": "APPROXIMATE_ASYMPTOTIC",
         "sample_adequate": x.size >= 30},
        {"instrument": "residuals", "test": "arch_lm", "p_value": arch["p_value"],
         "method": "asymptotic_chi2_approximate", "approximation": "APPROXIMATE_ASYMPTOTIC",
         "sample_adequate": x.size >= 30},
    ]
    fdr, eligible_fdr, excluded_fdr = apply_fdr_family(fdr_tests, alpha=alpha)
    q_by_test = {t["test"]: t.get("q_value") for t in eligible_fdr + excluded_fdr}
    sig_by_test = {t["test"]: bool(t.get("significant_after_fdr")) for t in eligible_fdr + excluded_fdr}
    mean = float(np.mean(x))
    std = float(np.std(x, ddof=1)) if x.size > 1 else 0.0
    skew = float(np.mean(((x - mean) / std) ** 3)) if std > 1e-18 else None
    kurtosis = float(np.mean(((x - mean) / std) ** 4) - 3.0) if std > 1e-18 else None
    return result_envelope("residual_diagnostics", {
        "observations": x.size,
        "summary": {"mean": mean, "std": std, "skewness": skew, "excess_kurtosis": kurtosis},
        "tests": {
            "adf": {"t_statistic": adf["t_statistic"], "p_value": adf["p_value_normal_approx"],
                    "p_value_method": "adf_normal_approximation", "q_value": q_by_test.get("adf"),
                    "significant_after_fdr": sig_by_test.get("adf", False),
                    "stationary_at_5": adf["stationary_at_5"]},
            "kpss": {"statistic": kpss["statistic"], "stationary_at_5": kpss["stationary_at_5"],
                     "fdr_family": "EXCLUDED_NO_P_VALUE_REPORTED"},
            "ljung_box": {"statistic": lb["statistic"], "p_value": lb["p_value"], "q_value": q_by_test.get("ljung_box"),
                          "significant_after_fdr": sig_by_test.get("ljung_box", False),
                          "autocorrelation_detected_at_5": lb["autocorrelation_detected_at_5"]},
            "ljung_box_squared": {"statistic": lb_sq["statistic"], "p_value": lb_sq["p_value"],
                                  "q_value": q_by_test.get("ljung_box_squared"),
                                  "significant_after_fdr": sig_by_test.get("ljung_box_squared", False)},
            "arch_lm": {"statistic": arch["statistic"], "p_value": arch["p_value"], "q_value": q_by_test.get("arch_lm"),
                        "significant_after_fdr": sig_by_test.get("arch_lm", False),
                        "heteroskedastic_at_5": arch["heteroskedastic_at_5"]},
        },
        "bootstrap_mean_ci": {"lower": boot["lower"], "upper": boot["upper"], "estimate": boot_mean_estimate,
                              "confidence_level": boot["confidence_level"], "method": boot_method,
                              "autocorrelation_aware": boot_method != "iid_percentile_bootstrap", "seed": seed},
        "multiple_testing_control": fdr,
        "interpretation": (
            "Stationarity is supported when ADF rejects a unit root and KPSS does not reject stationarity; "
            "significant Ljung-Box or ARCH-LM indicates remaining structure in residuals."
        ),
        "limitations": [
            "Approximate critical values and asymptotic p-values; interpret as research diagnostics.",
            "KPSS is reported without a p-value and is excluded from the FDR family.",
            "Bootstrap CI uses non-overlapping block means when Ljung-Box detects autocorrelation, otherwise IID percentile bootstrap.",
        ],
    }, inputs={"lags": lags, "arch_lags": arch_lags, "n_boot": n_boot, "seed": seed})


def survivorship_and_lookahead_check(
    timestamps: Any, *, expected_interval_seconds: float | None = None,
    retrieved_at: Any = None,
) -> dict[str, Any]:
    """Check chronological integrity, gaps, duplicates and timestamp provenance."""
    if not isinstance(timestamps, (list, tuple)) or not timestamps:
        raise QuantResearchError("timestamps must be a non-empty list")
    parsed = []
    for value in timestamps:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise QuantResearchError("timestamps must be ISO-8601 strings") from exc
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise QuantResearchError("timestamps must include a timezone")
        parsed.append(dt.astimezone(timezone.utc))
    parsed.sort()
    duplicates = len(parsed) - len(set(parsed))
    gaps = 0
    if expected_interval_seconds is not None:
        if expected_interval_seconds <= 0:
            raise QuantResearchError("expected_interval_seconds must be positive")
        gaps = sum(max(0, round((b - a).total_seconds() / expected_interval_seconds) - 1)
                   for a, b in zip(parsed, parsed[1:]))
    future = sum(1 for dt in parsed if dt > datetime.now(timezone.utc))
    retrieval_valid = None
    if retrieved_at is not None:
        try:
            ret = datetime.fromisoformat(str(retrieved_at).replace("Z", "+00:00"))
            retrieval_valid = ret.tzinfo is not None and ret >= parsed[-1]
        except ValueError:
            retrieval_valid = False
    return result_envelope("survivorship_and_lookahead_check", {
        "observations": len(parsed),
        "start": parsed[0].isoformat(),
        "end": parsed[-1].isoformat(),
        "duplicate_timestamps": duplicates,
        "missing_intervals": gaps,
        "future_dated_observations": future,
        "retrieval_timestamp_valid": retrieval_valid,
        "lookahead_guard": "chronological ordering only; parameters must be fitted on earlier windows than evaluation",
        "survivorship_note": "Only supplied observations are evaluated; delisted or absent instruments are not reconstructed.",
    }, inputs={"expected_interval_seconds": expected_interval_seconds})


def apply_fdr_family(
    tests: list[dict[str, Any]],
    *,
    alpha: float = 0.05,
    symbol_key: str = "instrument",
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Shared FDR eligibility filter and Benjamini-Hochberg correction.

    Only sample-adequate tests with finite valid p-values enter the correction
    family. Excluded tests retain their raw p-value (or None) with q_value=None
    and never receive artificial adjusted values.
    """
    eligible, excluded = [], []
    for test in tests:
        value = test.get("p_value")
        if test.get("sample_adequate", True) is False:
            excluded.append({**test, "q_value": None, "significant_after_fdr": False,
                             "exclusion_reason": "insufficient_sample"})
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            excluded.append({**test, "q_value": None, "significant_after_fdr": False,
                             "exclusion_reason": "invalid_or_unavailable_p_value"})
        else:
            eligible.append({**test, "p_value": float(value)})
    if eligible:
        fdr = benjamini_hochberg_fdr([t["p_value"] for t in eligible], alpha=alpha)
    else:
        fdr = {"q_values": [], "discoveries": 0, "alpha": alpha, "method": "benjamini_hochberg",
               "limitations": ["No sample-adequate tests were available for multiple-testing correction."]}
    fdr["tests_entered"] = len(eligible)
    fdr["tests_excluded"] = len(excluded)
    fdr["tests_excluded_insufficient_sample"] = sum(1 for t in excluded if t["exclusion_reason"] == "insufficient_sample")
    fdr["tests_excluded_invalid_p_value"] = sum(1 for t in excluded if t["exclusion_reason"] == "invalid_or_unavailable_p_value")
    fdr["p_value_methods"] = sorted({t.get("method", "unspecified") for t in eligible})
    fdr["p_value_exactness"] = sorted({t.get("approximation", "UNLABELLED") for t in eligible})
    for i, t in enumerate(eligible):
        t["q_value"] = fdr["q_values"][i]
        t["significant_after_fdr"] = t["q_value"] <= alpha
    for t in excluded:
        t["q_value"] = None
        t["significant_after_fdr"] = False
    name = lambda t: t.get(symbol_key) or t.get("instrument") or t.get("symbol")
    fdr["eligible_tests"] = [
        {"instrument": name(t), "test": t["test"], "raw_p_value": t["p_value"],
         "q_value": t["q_value"], "method": t.get("method"),
         "approximation": t.get("approximation", "UNLABELLED"),
         "significant_after_fdr": t["significant_after_fdr"]}
        for t in eligible
    ]
    fdr["excluded_tests"] = [
        {"instrument": name(t), "test": t["test"],
         "raw_p_value": t.get("p_value") if isinstance(t.get("p_value"), (int, float)) and not isinstance(t.get("p_value"), bool) else None,
         "q_value": None, "reason": t["exclusion_reason"]}
        for t in excluded
    ]
    fdr["exactness"] = "mix_of_exact_discrete_and_approximate_asymptotic_methods"
    return fdr, eligible, excluded
