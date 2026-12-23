"""Tests for provider-backed capacity and market-impact calibration."""
import json
import math
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.quant_research import capacity_calibration as cc
from app.quant_research import data as quant_data
from app.quant_research.exports import build_research_report


def _bars(n=80, *, seed=7, symbol="AAPL", source="yahoo-us-equities", volume_mode="normal", gap=False, bad_timestamp=False):
    rng = np.random.default_rng(seed)
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    price = 100.0
    rows = []
    for i in range(n):
        ret = float(rng.normal(0.0003, 0.012))
        price *= (1 + ret)
        ts = base + timedelta(days=i + (2 if gap and i > 10 else 0))
        volume = 1_000_000.0 * (1 + 0.15 * math.sin(i / 4)) if volume_mode in ("normal", "outlier") else 0.0
        if volume_mode == "outlier" and i == n // 2:
            volume *= 50.0
        rows.append({
            "timestamp": "invalid-date" if bad_timestamp and i == 5 else ts.isoformat().replace("+00:00", "Z"),
            "retrieved_at": (ts + timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
            "open": price * 0.999, "high": price * 1.003, "low": price * 0.997,
            "close": price, "volume": volume, "status": "HISTORICAL",
            "source": source, "currency": "USD", "unit": "USD per share",
            "provider_symbol": symbol,
        })
    return rows


def _dataset(n=80, *, seed=7, **kwargs):
    raw = {"bars": _bars(n, seed=seed, **kwargs)}
    return quant_data.normalize_historical_bars(raw, symbol="AAPL", interval="1d", min_observations=30)


class CapacityCalibrationTests(unittest.TestCase):
    def test_valid_historical_observations_and_derived_estimates(self):
        ds = _dataset()
        result = cc.calibrate_instrument(ds, symbol="AAPL", n_boot=200, seed=42)
        self.assertEqual(result["status"], "CALIBRATED_RESEARCH_ESTIMATE")
        self.assertEqual(result["provider"], "yahoo-us-equities")
        self.assertEqual(result["observation_count"], 80)
        self.assertEqual(result["historical_period"]["start"], ds["observation_period"]["start"])
        self.assertGreater(result["observed"]["volume"]["average_daily_volume"], 0)
        self.assertGreater(result["observed"]["annualized_realized_volatility"], 0)
        self.assertGreater(result["observed"]["turnover"]["average_daily_turnover"], 0)
        impact = result["derived_estimates"]["impact"]
        self.assertEqual(len(impact["square_root_impact"]), 4)
        self.assertAlmostEqual(impact["square_root_impact"][0]["relative_impact_bps"],
                               result["observed"]["historical_daily_volatility"] * math.sqrt(0.001) * 10_000, places=6)
        self.assertEqual(impact["almgren_chriss"]["calibration_status"], "UNVALIDATED_UNCALIBRATED_COEFFICIENTS")
        self.assertTrue(result["out_of_sample_validation"]["lookahead_guard"])
        self.assertEqual(result["validation_status"], "VOLATILITY_OOS_CHECK_ONLY_IMPACT_UNVALIDATED")
        self.assertIn("not executable", result["limitations"][0])

    def test_bootstrap_reproducibility(self):
        ds = _dataset()
        a = cc.calibrate_instrument(ds, symbol="AAPL", n_boot=200, seed=99)
        b = cc.calibrate_instrument(ds, symbol="AAPL", n_boot=200, seed=99)
        self.assertEqual(a["observed"]["volume"]["bootstrap_ci_95"], b["observed"]["volume"]["bootstrap_ci_95"])
        self.assertEqual(a["observed"]["volatility_bootstrap_ci_95"], b["observed"]["volatility_bootstrap_ci_95"])
        self.assertLess(a["observed"]["volume"]["bootstrap_ci_95"]["lower"],
                        a["observed"]["volume"]["bootstrap_ci_95"]["upper"])

    def test_missing_and_zero_volume_never_fabricated(self):
        ds = _dataset(volume_mode="zero")
        result = cc.calibrate_instrument(ds, symbol="AAPL", n_boot=100)
        self.assertIsNone(result["observed"]["volume"])
        self.assertIsNone(result["observed"]["turnover"])
        self.assertIsNone(result["derived_estimates"]["impact"])
        reasons = " ".join(item["reason"] for item in result["unavailable_measurements"])
        self.assertIn("verified positive traded volume unavailable", reasons)
        self.assertTrue(any("zero or missing volume" in w for w in result["data_quality_warnings"]))

    def test_missing_intervals_and_duplicate_observations(self):
        ds = _dataset(gap=True)
        self.assertGreater(ds["diagnostics"]["missing_candles"], 0)
        result = cc.calibrate_instrument(ds, symbol="AAPL", n_boot=100)
        self.assertTrue(any("missing intervals" in w for w in result["data_quality_warnings"]))
        dup = {"bars": _bars(n=40) + [_bars(n=40)[0]]}
        with self.assertRaises(quant_data.QuantDataUnavailable):
            quant_data.normalize_historical_bars(dup, symbol="AAPL", interval="1d", min_observations=30)

    def test_invalid_timestamps_and_unit_mismatch(self):
        with self.assertRaises(quant_data.QuantDataUnavailable):
            quant_data.normalize_historical_bars({"bars": _bars(bad_timestamp=True)},
                                                 symbol="AAPL", interval="1d", min_observations=30)
        ds = _dataset()
        with self.assertRaises(quant_data.QuantDataUnavailable):
            quant_data.normalize_historical_bars(ds, symbol="AAPL", interval="1d",
                                                 expected_units="USD per barrel", min_observations=30)
        no_units = dict(ds)
        no_units["provenance"] = {**ds["provenance"], "units": None}
        result = cc.calibrate_instrument(no_units, symbol="AAPL", n_boot=100)
        self.assertIsNone(result["observed"]["turnover"])
        self.assertTrue(any("currency or price unit" in u["reason"] for u in result["unavailable_measurements"]))

    def test_insufficient_sample_and_outlier_sensitivity(self):
        unavailable = cc.calibrate_instrument(
            {"bars": _bars(n=12)}, symbol="AAPL", n_boot=100,
        )
        self.assertEqual(unavailable["status"], "UNAVAILABLE")
        normal = cc.calibrate_instrument(_dataset(), symbol="AAPL", n_boot=100)
        outlier = cc.calibrate_instrument(_dataset(volume_mode="outlier"), symbol="AAPL", n_boot=100)
        self.assertGreater(outlier["observed"]["volume"]["average_daily_volume"],
                           normal["observed"]["volume"]["average_daily_volume"])
        self.assertGreater(outlier["observed"]["volume"]["volume_coefficient_of_variation"],
                           normal["observed"]["volume"]["volume_coefficient_of_variation"])

    def test_genuine_l2_book_and_kyle_lambda(self):
        ds = _dataset()
        rng = np.random.default_rng(4)
        book = [{
            "bids": [[99.9 - i * 0.1, 5 + rng.random() * 3] for i in range(5)],
            "asks": [[100.0 + i * 0.1, 4 + rng.random() * 3] for i in range(5)],
        } for _ in range(25)]
        signed_flow = rng.normal(0, 1000, len(ds["returns"])).tolist()
        result = cc.calibrate_instrument(ds, symbol="AAPL", order_book=book,
                                         signed_order_flow=signed_flow, n_boot=100)
        self.assertTrue(result["observed"]["order_book"]["available"])
        self.assertEqual(result["observed"]["order_book"]["classification"], "OBSERVED_VERIFIED_L2_SNAPSHOTS")
        self.assertIsNotNone(result["observed"]["kyle_lambda"])

    def test_universe_fdr_and_provider_failure_no_db_write(self):
        datasets = {"AAPL": _dataset(seed=7), "MSFT": _dataset(seed=19)}
        specs = [
            {"symbol": "AAPL", "market_group": "us", "interval": "1d"},
            {"symbol": "MSFT", "market_group": "us", "interval": "1d"},
            {"symbol": "NOPE", "market_group": "us", "interval": "1d"},
        ]
        with patch.object(quant_data, "get_bars", side_effect=lambda sym, *a, **k: datasets[sym] if sym in datasets else {"bars": []}), \
             patch("app.market_store.store_batch", side_effect=AssertionError("must not write")):
            report = cc.calibrate_capacity_universe(specs, n_boot=100, seed=42)
        self.assertEqual(report["instruments_calibrated"], 2)
        self.assertEqual(report["instruments_unavailable"], 1)
        nope = next(r for r in report["instruments"] if r["instrument"] == "NOPE")
        self.assertEqual(nope["status"], "UNAVAILABLE")
        self.assertEqual(report["multiple_testing_control"]["method"], "benjamini_hochberg")
        ordered = sorted([t for r in report["instruments"] for t in r.get("fdr_tests", [])], key=lambda t: t["p_value"])
        qs = [t["q_value"] for t in ordered]
        self.assertTrue(all(a <= b for a, b in zip(qs, qs[1:])))

    def test_export_report_metadata(self):
        report = cc.calibrate_capacity_universe(
            [{"symbol": "AAPL", "market_group": "us", "interval": "1d"}],
            n_boot=100, seed=42,
        )
        payload, _, _ = build_research_report(report, fmt="json")
        d = json.loads(payload)
        self.assertEqual(d["model_version"], cc.CALIBRATION_VERSION)
        self.assertEqual(d["dataset"], "AAPL")
        self.assertIn("HISTORICAL_VERIFIED_PROVIDER_RESEARCH_ESTIMATE", d["data_classification"])
        pdf, media, _ = build_research_report(report, fmt="pdf")
        self.assertEqual(media, "application/pdf")
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))


class CapacityApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_endpoint_auth_and_no_leakage(self):
        ds = _dataset()
        payload = {"instruments": [{"symbol": "AAPL", "market_group": "us", "interval": "1d"}], "n_boot": 100}
        with patch.object(quant_data, "get_bars", return_value=ds):
            res = self.client.post("/api/research/capacity/calibrate", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["instruments_calibrated"], 1)
        self.assertEqual(res.json()["instruments"][0]["provider"], "yahoo-us-equities")
        token = "c" * 48
        with patch.dict(os.environ, {"API_AUTH_REQUIRED": "true", "API_AUTH_TOKEN": token}):
            denied = self.client.post("/api/research/capacity/calibrate", json=payload)
            self.assertIn(denied.status_code, (401, 403))
            self.assertNotIn(token, denied.text)


if __name__ == "__main__":
    unittest.main()
