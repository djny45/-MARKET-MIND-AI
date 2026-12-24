"""Tests for rigorous statistical validation and residual diagnostics."""
import unittest

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.quant_research import orchestration, statistical_validation as sv


def _iid(seed=11, n=300):
    return np.random.default_rng(seed).normal(0.0, 0.01, n)


def _ar1(seed=12, n=300, rho=0.7):
    rng = np.random.default_rng(seed)
    out = np.zeros(n)
    for i in range(1, n):
        out[i] = rho * out[i - 1] + 0.01 * rng.standard_normal()
    return out


def _random_walk(seed=13, n=400):
    return np.cumsum(np.random.default_rng(seed).normal(0.0, 0.01, n))


def _vol_clustered(seed=14, n=400):
    rng = np.random.default_rng(seed)
    vols = np.where((np.arange(n) // 10) % 2 == 0, 0.002, 0.03)
    return rng.normal(0.0, 1.0, n) * vols


class StatisticalValidationTests(unittest.TestCase):
    def test_adf_distinguishes_stationary_from_random_walk(self):
        stationary = sv.augmented_dickey_fuller(_ar1(), max_lags=2)
        rw = sv.augmented_dickey_fuller(_random_walk(), max_lags=2)
        self.assertTrue(stationary["stationary_at_5"])
        self.assertFalse(rw["stationary_at_5"])
        self.assertLess(stationary["t_statistic"], rw["t_statistic"])

    def test_kpss_distinguishes_stationary_from_random_walk(self):
        stationary = sv.kpss_stationarity(_ar1(rho=0.3))
        rw = sv.kpss_stationarity(_random_walk())
        self.assertTrue(stationary["stationary_at_5"])
        self.assertFalse(rw["stationary_at_5"])
        self.assertLess(stationary["statistic"], rw["statistic"])

    def test_ljung_box_detects_autocorrelation(self):
        iid = sv.ljung_box(_iid(), lags=8)
        ar = sv.ljung_box(_ar1(), lags=8)
        self.assertGreater(iid["p_value"], 0.05)
        self.assertLess(ar["p_value"], 0.05)
        self.assertTrue(ar["autocorrelation_detected_at_5"])

    def test_arch_lm_detects_volatility_clustering(self):
        iid = sv.arch_lm_test(_iid(n=400), lags=5)
        clustered = sv.arch_lm_test(_vol_clustered(), lags=5)
        self.assertGreater(iid["p_value"], 0.05)
        self.assertLess(clustered["p_value"], 0.05)
        self.assertTrue(clustered["heteroskedastic_at_5"])

    def test_bootstrap_ci_covers_mean_and_is_reproducible(self):
        x = _iid(seed=21, n=120) + 0.003
        a = sv.bootstrap_confidence_interval(x, n_boot=500, seed=99)
        b = sv.bootstrap_confidence_interval(x, n_boot=500, seed=99)
        self.assertEqual((a["estimate"], a["lower"], a["upper"], a["bootstrap_samples"]),
                         (b["estimate"], b["lower"], b["upper"], b["bootstrap_samples"]))
        self.assertLess(a["lower"], a["estimate"])
        self.assertGreater(a["upper"], a["estimate"])
        self.assertLessEqual(a["lower"], 0.003)
        self.assertGreaterEqual(a["upper"], 0.003)

    def test_residual_diagnostics_combines_tests_and_fdr(self):
        diag = sv.residual_diagnostics(_vol_clustered(), lags=8, arch_lags=5, n_boot=200, seed=7)
        self.assertIn("adf", diag["tests"])
        self.assertIn("kpss", diag["tests"])
        self.assertIn("ljung_box", diag["tests"])
        self.assertIn("arch_lm", diag["tests"])
        self.assertEqual(diag["multiple_testing_control"]["method"], "benjamini_hochberg")
        fdr = diag["multiple_testing_control"]
        self.assertEqual(fdr["tests_entered"], 4)
        self.assertEqual(fdr["tests_excluded"], 0)
        self.assertIn("adf_normal_approximation", fdr["p_value_methods"])
        self.assertIn("asymptotic_chi2_approximate", fdr["p_value_methods"])
        for name in ("adf", "ljung_box", "ljung_box_squared", "arch_lm"):
            self.assertIn("q_value", diag["tests"][name])
            self.assertIn("significant_after_fdr", diag["tests"][name])
        self.assertIsNotNone(diag["tests"]["adf"]["p_value"])
        self.assertEqual(diag["tests"]["kpss"]["fdr_family"], "EXCLUDED_NO_P_VALUE_REPORTED")
        self.assertIn("method", diag["bootstrap_mean_ci"])
        again = sv.residual_diagnostics(_vol_clustered(), lags=8, arch_lags=5, n_boot=200, seed=7)
        self.assertEqual(diag["bootstrap_mean_ci"], again["bootstrap_mean_ci"])
        self.assertEqual(diag["multiple_testing_control"]["q_values"], again["multiple_testing_control"]["q_values"])
        self.assertLess(diag["bootstrap_mean_ci"]["lower"], diag["bootstrap_mean_ci"]["upper"])
        self.assertIn("excess_kurtosis", diag["summary"])

    def test_survivorship_and_lookahead_check(self):
        from datetime import datetime, timedelta, timezone
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        ts = [(base + timedelta(days=i)).isoformat() for i in range(10)] + [(base + timedelta(days=2)).isoformat()]
        res = sv.survivorship_and_lookahead_check(ts, expected_interval_seconds=86400,
                                                  retrieved_at=(base + timedelta(days=20)).isoformat())
        self.assertEqual(res["duplicate_timestamps"], 1)
        self.assertEqual(res["missing_intervals"], 0)
        self.assertEqual(res["future_dated_observations"], 0)
        self.assertTrue(res["retrieval_timestamp_valid"])
        self.assertIn("survivorship_note", res)

    def test_invalid_inputs_fail_closed(self):
        with self.assertRaises(sv.QuantResearchError):
            sv.augmented_dickey_fuller([0.1, 0.2])
        with self.assertRaises(sv.QuantResearchError):
            sv.ljung_box(np.zeros(50), lags=5)
        with self.assertRaises(sv.QuantResearchError):
            sv.bootstrap_confidence_interval([1, 2, 3], n_boot=10)

    def test_orchestration_and_api_dispatch(self):
        self.assertIn("statistical_validation", orchestration.CAPABILITIES)
        self.assertIn("walk_forward_validation", orchestration.METHOD_DISPATCH)
        client = TestClient(app)
        r = client.post("/api/quant/method/residual_diagnostics", json={"parameters": {"returns": _vol_clustered().tolist(), "n_boot": 100}})
        self.assertEqual(r.status_code, 200)
        self.assertIn("multiple_testing_control", r.json())
        run = client.post("/api/quant/run", json={
            "objective": "stationarity and residual diagnostics with bootstrap confidence",
            "payload": {"returns": _ar1().tolist(), "n_boot": 100},
            "record": False,
        })
        self.assertEqual(run.status_code, 200)
        self.assertIn("statistical_validation", run.json()["results"])


if __name__ == "__main__":
    unittest.main()
