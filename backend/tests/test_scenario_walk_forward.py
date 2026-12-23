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
        self.assertEqual(a["status"], "VALIDATED")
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
        self.assertEqual(report["instruments_validated"], 2)
        self.assertEqual(report["instruments_unavailable"], 1)
        nope = next(r for r in report["instruments"] if r["symbol"] == "NOPE")
        self.assertEqual(nope["status"], "UNAVAILABLE")
        self.assertNotIn("simulated_tp_probability", nope)
        fdr = report["multiple_testing_control"]
        self.assertEqual(fdr["method"], "benjamini_hochberg")
        ordered = sorted([t for r in report["instruments"] for t in r.get("fdr_tests", [])], key=lambda t: t["p_value"])
        qs = [t["q_value"] for t in ordered]
        self.assertTrue(all(a <= b for a, b in zip(qs, qs[1:])))
        self.assertEqual(len(qs), sum(len(r.get("fdr_tests", [])) for r in report["instruments"]))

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
        self.assertEqual(res.json()["instruments_validated"], 1)
        self.assertEqual(res.json()["instruments"][0]["provenance"]["provider"], "yahoo-us-equities")
        token = "w" * 48
        with patch.dict(os.environ, {"API_AUTH_REQUIRED": "true", "API_AUTH_TOKEN": token}):
            denied = self.client.post("/api/research/scenarios/validate", json=payload)
            self.assertIn(denied.status_code, (401, 403))
            self.assertNotIn(token, denied.text)


if __name__ == "__main__":
    unittest.main()
