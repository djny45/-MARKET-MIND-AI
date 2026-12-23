"""Walk-forward multi-instrument Monte Carlo validation tests."""
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.quant_research import data as quant_data
from app.quant_research import scenario_validation as wfv
from app.quant_research.exports import build_research_report
from app.quant_research.foundation import QuantResearchError


def _dataset(seed=7, n=180, sigma=0.012, drift=0.0004, source="yahoo-us-equities"):
    returns = np.random.default_rng(seed).normal(drift, sigma, n)
    closes = (100.0 * np.cumprod(1.0 + returns)).tolist()
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    bars = []
    for i, close in enumerate(closes):
        ts = base + timedelta(days=i)
        bars.append({
            "timestamp": ts.isoformat().replace("+00:00", "Z"),
            "retrieved_at": (ts + timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
            "open": close * 0.999, "high": close * 1.002, "low": close * 0.998,
            "close": close, "volume": 1000 + i, "status": "HISTORICAL",
            "source": source, "currency": "USD", "unit": "USD per share",
        })
    return {
        "symbol": "AAPL", "interval": "1d", "count": n, "bars": bars,
        "closes": closes, "returns": returns.tolist(), "log_returns": np.log(1 + returns).tolist(),
        "spread": closes, "observation_period": {"start": bars[0]["timestamp"], "end": bars[-1]["timestamp"]},
        "retrieval_timestamp": bars[-1]["retrieved_at"],
        "provenance": {"provider_source": source, "status": "HISTORICAL", "currency": "USD", "units": "USD per share"},
        "diagnostics": {"missing_candles": 0, "irregular_intervals": 0},
        "data_classification": "HISTORICAL_VERIFIED_PROVIDER",
    }


class WalkForwardValidationTests(unittest.TestCase):
    def test_deterministic_seed_and_lookahead_guard(self):
        ds = _dataset()
        a = wfv.walk_forward_instrument_validation(ds, symbol="AAPL", n_simulations=1000,
                                                     horizon=10, windows=2, seed=42)
        b = wfv.walk_forward_instrument_validation(ds, symbol="AAPL", n_simulations=1000,
                                                     horizon=10, windows=2, seed=42)
        self.assertEqual(a["folds"], b["folds"])
        self.assertIn(a["status"], ("VALIDATED", "PARTIALLY_VALIDATED"))
        self.assertEqual(a["validation_status"], a["status"])
        if a["calibration_p_values"]["tp_calibration"] is not None:
            self.assertTrue(all(t["exact"] for t in a["tests"]))
            self.assertEqual([t["method"] for t in a["tests"]], ["exact_binomial_two_sided"] * 2)
        self.assertTrue(all(f["lookahead_guard"]["disjoint_holdout"] for f in a["folds"]))
        self.assertIn("tp_calibration_error", a)
        self.assertIn("sl_calibration_error", a)

    def test_capacity_turnover_and_cost_identity(self):
        ds = _dataset()
        result = wfv.walk_forward_instrument_validation(ds, symbol="AAPL", n_simulations=1000,
                                                         horizon=10, windows=2, cost_bps=10,
                                                         capacity_usd=2_000_000, seed=5)
        cap = result["turnover_capacity"]
        self.assertIsNotNone(cap)
        self.assertAlmostEqual(cap["transaction_cost_usd"],
                               cap["turnover"] * cap["transaction_cost_rate"] * cap["capacity_usd"], places=6)
        self.assertEqual(cap["capacity_usd"], 2_000_000)

    def test_fdr_and_unavailable_rows(self):
        datasets = {"AAPL": _dataset(seed=7), "MSFT": _dataset(seed=19)}
        specs = [
            {"symbol": "AAPL", "market_group": "us", "interval": "1d"},
            {"symbol": "MSFT", "market_group": "us", "interval": "1d"},
            {"symbol": "NOPE", "market_group": "us", "interval": "1d"},
        ]
        with patch.object(quant_data, "get_bars", side_effect=lambda sym, *a, **k: datasets[sym] if sym in datasets else {"bars": []}):
            report = wfv.validate_scenario_universe(specs, horizon=10, n_simulations=1000, windows=2, seed=42)
        self.assertEqual(report["instruments_validated"], 0)
        self.assertEqual(report["instruments_unavailable"], 1)
        self.assertEqual(report["summary"]["discoveries_after_fdr"], 4)
        for row in report["instruments"]:
            if row["status"] != "UNAVAILABLE":
                self.assertEqual(row["status"], "UNVALIDATED")
                self.assertGreater(row["fdr_discoveries"], 0)
        nope = next(r for r in report["instruments"] if r["symbol"] == "NOPE")
        self.assertEqual(nope["status"], "UNAVAILABLE")
        self.assertNotIn("simulated_tp_probability", nope)
        fdr = report["multiple_testing_control"]
        self.assertEqual(fdr["method"], "benjamini_hochberg")
        eligible = [t for r in report["instruments"] for t in r.get("fdr_tests", []) if t.get("q_value") is not None]
        ordered = sorted(eligible, key=lambda t: t["p_value"])
        qs = [t["q_value"] for t in ordered]
        self.assertTrue(all(a <= b for a, b in zip(qs, qs[1:])))
        self.assertEqual(len(qs), fdr["tests_entered"])
        self.assertEqual(fdr["tests_entered"] + fdr["tests_excluded"],
                         sum(len(r.get("fdr_tests", [])) for r in report["instruments"]))
        self.assertIn("exact_binomial_two_sided", fdr["p_value_methods"])
        self.assertIn("EXACT_DISCRETE_TEST", fdr["p_value_exactness"])
        self.assertIn(report["instruments"][0]["validation_status"], ("VALIDATED", "PARTIALLY_VALIDATED", "UNVALIDATED"))

    def test_export_contains_provenance_and_version(self):
        ds = _dataset()
        report = wfv.validate_scenario_universe(
            [{"symbol": "AAPL", "market_group": "us", "interval": "1d"}],
            horizon=10, n_simulations=1000, windows=2, seed=42,
        )
        payload, media, _ = build_research_report(report, dataset=ds, fmt="json")
        d = json.loads(payload)
        self.assertEqual(d["model_version"], "mc-scenario-engine-1.0.0")
        self.assertEqual(d["provider"], "yahoo-us-equities")
        pdf, media_pdf, _ = build_research_report(report, dataset=ds, fmt="pdf")
        self.assertEqual(media_pdf, "application/pdf")
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))


class ExactBinomialAndEvidenceStatusTests(unittest.TestCase):
    def test_exact_binomial_vs_normal_approximation(self):
        exact = wfv._binomial_p_value(18, 20, 0.5)
        self.assertTrue(exact["exact"])
        self.assertEqual(exact["method"], "exact_binomial_two_sided")
        self.assertAlmostEqual(exact["p_value"], 0.0004024506, places=8)
        approx = wfv._binomial_p_value(1000, 2100, 0.5)
        self.assertFalse(approx["exact"])
        self.assertEqual(approx["method"], "normal_approximation_with_continuity_correction")
        self.assertIsNone(wfv._binomial_p_value(1, 4, 0.5)["p_value"])

    def test_fdr_excludes_small_samples_and_invalid_p_values(self):
        tests = [
            {"symbol": "A", "test": "tp_calibration", "p_value": 0.02, "method": "exact_binomial_two_sided", "sample_adequate": True},
            {"symbol": "B", "test": "tp_calibration", "p_value": 0.01, "method": "exact_binomial_two_sided", "sample_adequate": False},
            {"symbol": "C", "test": "tp_calibration", "p_value": None, "sample_adequate": True},
            {"symbol": "D", "test": "tp_calibration", "p_value": -0.1, "sample_adequate": True},
        ]
        fdr, eligible, excluded = wfv.sv.apply_fdr_family(tests, alpha=0.05, symbol_key="symbol")
        self.assertEqual(fdr["tests_entered"], 1)
        self.assertEqual(fdr["tests_excluded"], 3)
        self.assertEqual(fdr["tests_excluded_insufficient_sample"], 1)
        self.assertEqual(fdr["tests_excluded_invalid_p_value"], 2)
        self.assertEqual(eligible[0]["q_value"], 0.02)
        self.assertTrue(all(t["q_value"] is None for t in excluded))

    def test_status_requires_evidence_not_completion(self):
        def _row(symbol, p):
            return {
                "symbol": symbol, "status": "VALIDATED", "holdout_observations": 40,
                "tp_calibration_error": 0.01, "sl_calibration_error": 0.01,
                "turnover_capacity": None,
                "provenance": {"provider": "yahoo-us-equities"},
                "tests": [
                    {"symbol": symbol, "test": "tp_calibration", "p_value": p,
                     "method": "exact_binomial_two_sided", "sample_adequate": True},
                ],
            }
        ds = _dataset()
        with patch.object(quant_data, "get_bars", return_value=ds), \
             patch.object(wfv, "walk_forward_instrument_validation",
                          side_effect=lambda dataset, symbol, **k: _row(symbol, 0.8 if symbol == "AAPL" else 0.001)):
            report = wfv.validate_scenario_universe(
                [{"symbol": "AAPL", "market_group": "us"}, {"symbol": "MSFT", "market_group": "us"}],
                horizon=10, n_simulations=1000, windows=2, seed=7,
            )
        by_symbol = {r["symbol"]: r for r in report["instruments"]}
        self.assertEqual(by_symbol["AAPL"]["status"], "VALIDATED")
        self.assertEqual(by_symbol["AAPL"]["fdr_discoveries"], 0)
        self.assertEqual(by_symbol["MSFT"]["status"], "UNVALIDATED")
        self.assertEqual(by_symbol["MSFT"]["fdr_discoveries"], 1)
        self.assertEqual(report["multiple_testing_control"]["discoveries"], 1)
        self.assertEqual(report["instruments_validated"], 1)
        self.assertEqual(report["instruments_unvalidated"], 1)

    def test_small_holdout_is_insufficient_data(self):
        ds = _dataset(seed=5, n=60)
        result = wfv.walk_forward_instrument_validation(
            ds, symbol="AAPL", horizon=10, windows=1, n_simulations=1000, seed=3,
        )
        self.assertEqual(result["status"], "INSUFFICIENT_DATA")
        self.assertEqual(result["validation_status"], "INSUFFICIENT_DATA")

    def test_invalid_parameters_fail_fast_not_unavailable_rows(self):
        specs = [{"symbol": "AAPL", "market_group": "us"}]
        for kwargs in (
            {"model": "not_a_model"}, {"n_simulations": 2000}, {"windows": 99},
            {"fdr_alpha": 0.9}, {"horizon": 0}, {"tp_pct": 0}, {"cost_bps": -1},
            {"seed": -1}, {"capacity_usd": 0},
        ):
            with self.assertRaises(QuantResearchError, msg=str(kwargs)):
                wfv.validate_scenario_universe(specs, **kwargs)

    def test_universe_dedup_invalid_specs_and_coverage(self):
        datasets = {"AAPL": _dataset(seed=7), "MSFT": _dataset(seed=19)}
        specs = [
            {"symbol": "AAPL", "market_group": "us", "interval": "1d"},
            {"symbol": "aapl", "market_group": "us", "interval": "1d"},
            {"symbol": "MSFT", "market_group": "us", "interval": "1d"},
            {"symbol": "EURUSD", "market_group": "forex", "interval": "1d"},
            {"symbol": "BAD SYMBOL", "market_group": "us"},
            {"symbol": "AAPL", "market_group": "us", "interval": "5m"},
        ]
        with patch.object(quant_data, "get_bars", side_effect=lambda sym, *a, **k: datasets[sym] if sym in datasets else {"bars": []}):
            report = wfv.validate_scenario_universe(specs, horizon=10, n_simulations=1000, windows=2, seed=42)
        self.assertEqual(report["instruments_requested"], 6)
        cov = report["coverage"]
        self.assertEqual(cov["instruments_with_verified_observations"], 2)
        self.assertEqual(cov["instruments_unavailable"], 4)
        self.assertEqual(cov["instruments_excluded"], 4)
        reasons = [e["reason"] for e in cov["excluded_instruments"]]
        self.assertIn("duplicate instrument in validation universe", reasons)
        self.assertIn("invalid instrument identifier", reasons)
        self.assertIn("unsupported interval", reasons)
        self.assertEqual(report["instruments_unavailable"], 4)
        self.assertEqual(sum(report["validation_status_counts"].values()), 6)
        msft = next(r for r in report["instruments"] if r["symbol"] == "MSFT")
        self.assertEqual(msft["market_group"], "us")
        self.assertIn("holdout_observations", msft)

    def test_route_bounds_and_discovery_coverage(self):
        ds = _dataset()
        client = TestClient(app)
        with patch.object(quant_data, "available_market_symbols", return_value={
            "market_groups": {"us": [{"symbol": "AAPL", "status": "HISTORICAL", "source": "yahoo-us-equities"}]},
            "data_status": "verified_five_market_pipeline",
        }), patch.object(quant_data, "get_bars", return_value=ds):
            res = client.post("/api/research/scenarios/validate", json={
                "max_symbols": 5, "horizon": 10, "windows": 2, "n_simulations": 1000, "seed": 42,
            })
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["coverage"]["total_instruments_discovered"], 1)
        self.assertEqual(body["coverage"]["instruments_with_verified_observations"], 1)
        for payload in (
            {"fdr_alpha": 0.9}, {"windows": 50}, {"seed": -1}, {"horizon": 0},
            {"tp_pct": 0}, {"cost_bps": -1}, {"instruments": [{} for _ in range(30)]},
        ):
            bad = client.post("/api/research/scenarios/validate", json=payload)
            self.assertEqual(bad.status_code, 422, msg=str(payload))
        for payload in (
            {"model": "bogus", "instruments": [{"symbol": "AAPL"}]},
            {"n_simulations": 2000, "instruments": [{"symbol": "AAPL"}]},
        ):
            bad = client.post("/api/research/scenarios/validate", json=payload)
            self.assertEqual(bad.status_code, 400, msg=str(payload))
            self.assertIn("detail", bad.json())


class WalkForwardApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_validate_endpoint_and_auth(self):
        ds = _dataset()
        payload = {
            "instruments": [{"symbol": "AAPL", "market_group": "us", "interval": "1d"}],
            "horizon": 10, "n_simulations": 1000, "windows": 2, "seed": 42,
        }
        with patch.object(quant_data, "get_bars", return_value=ds):
            res = self.client.post("/api/research/scenarios/validate", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["instruments_validated"], 0)
        self.assertEqual(res.json()["instruments"][0]["status"], "UNVALIDATED")
        self.assertEqual(res.json()["multiple_testing_control"]["tests_entered"], 2)
        self.assertEqual(res.json()["instruments"][0]["provenance"]["provider"], "yahoo-us-equities")
        token = "w" * 48
        with patch.dict(os.environ, {"API_AUTH_REQUIRED": "true", "API_AUTH_TOKEN": token}):
            denied = self.client.post("/api/research/scenarios/validate", json=payload)
            self.assertIn(denied.status_code, (401, 403))
            self.assertNotIn(token, denied.text)


if __name__ == "__main__":
    unittest.main()
