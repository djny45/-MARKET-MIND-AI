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
from app.quant_research import microstructure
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


def _dataset(n=80, *, seed=7, symbol="AAPL", **kwargs):
    raw = {"bars": _bars(n, seed=seed, symbol=symbol, **kwargs)}
    return quant_data.normalize_historical_bars(raw, symbol=symbol, interval="1d", min_observations=30)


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
        self.assertEqual(result["validation_status"], "UNVALIDATED_UNCALIBRATED_COEFFICIENTS")
        self.assertEqual(result["coefficient_calibration_status"], "UNVALIDATED_UNCALIBRATED_COEFFICIENTS")
        self.assertEqual(result["capacity_disclaimer"], cc.CAPACITY_DISCLAIMER)
        self.assertIn("UNAVAILABLE", result["metric_classifications"].values())
        self.assertEqual(result["derived_estimates"]["impact"]["almgren_chriss"]["calibration_status"],
                         "UNVALIDATED_UNCALIBRATED_COEFFICIENTS")
        self.assertGreaterEqual(len(result["derived_estimates"]["impact"]["almgren_chriss"]["parameter_sensitivity"]["scenarios"]), 5)
        self.assertEqual(result["walk_forward_volatility_validation"]["lookahead_guard"], True)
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
        self.assertEqual(result["observed"]["order_book"]["classification"], "OBSERVED")
        self.assertIsNotNone(result["observed"]["kyle_lambda"])
        malformed = cc.calibrate_instrument(
            ds, symbol="AAPL", order_book=[{"bids": [[[1.0], 1.0]], "asks": [[2.0, 1.0]]}] * 25, n_boot=100,
        )
        self.assertFalse(malformed["observed"]["order_book"]["available"])
        self.assertTrue(any(u["measurement"] == "spread_and_order_book_depth" for u in malformed["unavailable_measurements"]))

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
        ordered = sorted([t for r in report["instruments"] for t in r.get("fdr_tests", [])
                          if t.get("q_value") is not None], key=lambda t: t["p_value"])
        qs = [t["q_value"] for t in ordered]
        self.assertTrue(all(a <= b for a, b in zip(qs, qs[1:])))
        self.assertEqual(report["coverage"]["instruments_eligible_for_calibration"], 2)
        self.assertEqual(report["coverage"]["instruments_excluded"], 1)
        self.assertEqual(report["aggregates"]["sample_size"], 2)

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

    def test_export_preserves_universe_rows_and_metadata(self):
        datasets = {"AAPL": _dataset(seed=7), "MSFT": _dataset(seed=19, symbol="MSFT")}
        specs = [
            {"symbol": "AAPL", "market_group": "us", "interval": "1d"},
            {"symbol": "MSFT", "market_group": "us", "interval": "1d"},
            {"symbol": "NOPE", "market_group": "us", "interval": "1d"},
        ]
        with patch.object(quant_data, "get_bars", side_effect=lambda sym, *a, **k: datasets[sym] if sym in datasets else {"bars": []}):
            report = cc.calibrate_capacity_universe(specs, n_boot=100, seed=42)
        payload, _, _ = build_research_report(report, fmt="json")
        d = json.loads(payload)
        self.assertEqual(d["provider"], "yahoo-us-equities")
        self.assertEqual(d["dataset"], "multi_instrument_universe")
        self.assertEqual(d["capacity_disclaimer"], cc.CAPACITY_DISCLAIMER)
        self.assertTrue(d["observation_period"]["start"])
        self.assertTrue(d["retrieval_timestamp"])
        csv_payload, media, _ = build_research_report(report, fmt="csv")
        self.assertEqual(media, "text/csv; charset=utf-8")
        text = csv_payload.decode("utf-8")
        self.assertIn("results.instruments[0].instrument,AAPL", text)
        self.assertIn("results.instruments[1].instrument,MSFT", text)
        self.assertIn("model_comparison", text)
        self.assertIn("square_root_impact", text)
        self.assertIn(cc.CAPACITY_DISCLAIMER, text)
        pdf, _, _ = build_research_report(report, fmt="pdf")
        pdf_text = pdf.decode("latin-1")
        self.assertIn("instruments[0].instrument: AAPL", pdf_text)
        self.assertIn("Capacity disclaimer:", pdf_text)

    def test_flatten_recurses_and_bounds_lists(self):
        from app.quant_research.exports import _flatten
        rows = _flatten({"items": [{"a": 1}, {"a": 2}]}, "results")
        self.assertIn(("results.items[0].a", "1"), rows)
        self.assertIn(("results.items[1].a", "2"), rows)
        big = _flatten({"items": [{"a": i} for i in range(250)]}, "results")
        self.assertTrue(any("250 items" in v for _, v in big))
        self.assertLessEqual(len(big), 102)


class CoefficientCalibrationTests(unittest.TestCase):
    def _execution_prints(self, *, true_k=1.7, n=60, seed=3):
        rng = np.random.default_rng(seed)
        p = rng.uniform(0.001, 0.10, n)
        v = rng.uniform(0.01, 0.05, n)
        baseline = v * np.sqrt(p) * 10_000
        bps = true_k * baseline * (1 + rng.normal(0, 0.04, n))
        return [{"participation_rate": float(p[i]), "daily_volatility": float(v[i]),
                 "realized_impact_bps": float(bps[i])} for i in range(n)]

    def test_square_root_coefficient_calibration_and_stability(self):
        obs = self._execution_prints(true_k=1.7)
        a = cc.calibrate_square_root_coefficient(obs, n_boot=200, seed=11)
        b = cc.calibrate_square_root_coefficient(obs, n_boot=200, seed=11)
        self.assertIn(a["status"], ("VALIDATED", "PARTIALLY_VALIDATED"))
        self.assertEqual(a["coefficient_classification"], "ESTIMATED_COEFFICIENT")
        self.assertAlmostEqual(a["coefficient"], 1.7, delta=0.35)
        self.assertEqual(a["bootstrap_ci_95"], b["bootstrap_ci_95"])
        self.assertLess(a["bootstrap_ci_95"]["lower"], a["coefficient"])
        self.assertGreater(a["bootstrap_ci_95"]["upper"], a["coefficient"])
        self.assertGreaterEqual(len(a["rolling_coefficient_stability"]), 2)
        self.assertTrue(a["out_of_sample"]["lookahead_guard"])
        self.assertIn("mape", a["out_of_sample"])
        comp = a["estimator_comparison"]
        self.assertEqual(comp["primary_estimator"], "median")
        self.assertAlmostEqual(comp["median_coefficient"], a["coefficient"], places=12)
        self.assertAlmostEqual(comp["least_squares_through_origin_coefficient"], 1.7, delta=0.35)
        self.assertTrue(comp["stable_within_factor_1_5"])
        self.assertEqual(comp["least_squares_bootstrap_ci_95"]["estimator"], "least_squares_through_origin")
        self.assertIn("rmse_bps_least_squares", a["out_of_sample"])

    def test_bool_and_string_impact_observations_rejected(self):
        obs = self._execution_prints(true_k=1.7)
        polluted = obs + [
            {"participation_rate": True, "daily_volatility": 0.02, "realized_impact_bps": 9999.0},
            {"participation_rate": "0.05", "daily_volatility": 0.02, "realized_impact_bps": 9999.0},
            {"participation_rate": 0.05, "daily_volatility": None, "realized_impact_bps": 5.0},
        ]
        clean = cc.calibrate_square_root_coefficient(obs, n_boot=200, seed=11)
        with_pollution = cc.calibrate_square_root_coefficient(polluted, n_boot=200, seed=11)
        self.assertEqual(with_pollution["observations"], clean["observations"])
        self.assertEqual(with_pollution["coefficient"], clean["coefficient"])

    def test_estimator_divergence_blocks_validated_status(self):
        obs = self._execution_prints(true_k=1.7)
        for i in range(0, len(obs), 10):
            obs[i]["realized_impact_bps"] *= 20.0
        result = cc.calibrate_square_root_coefficient(obs, n_boot=200, seed=11)
        self.assertFalse(result["estimator_comparison"]["stable_within_factor_1_5"])
        self.assertGreater(result["estimator_comparison"]["ratio_least_squares_to_median"], 1.5)
        self.assertEqual(result["status"], "PARTIALLY_VALIDATED")
        # Median remains robust to the injected outliers.
        self.assertAlmostEqual(result["coefficient"], 1.7, delta=0.35)

    def test_trade_level_kyle_from_genuine_prints(self):
        from app.public_data_backups import AggTradePrint
        from datetime import timedelta as _td
        rng = np.random.default_rng(8)
        base = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
        price, trades = 100.0, []
        for i in range(120):
            buyer_maker = bool(rng.integers(0, 2))
            qty = float(rng.uniform(0.5, 2.0))
            signed = -qty if buyer_maker else qty
            price += 0.01 * signed + float(rng.normal(0, 0.002))
            trades.append(AggTradePrint(
                timestamp=base + _td(seconds=i), price=price, quantity=qty,
                is_buyer_maker=buyer_maker, agg_id=i,
            ))
        with patch("app.public_data_backups.binance_aggtrades", return_value=(trades, {"provider": "binance-public"})):
            result = cc.fetch_trade_level_kyle("BTCUSDT", limit=1000)
        self.assertEqual(result["status"], "CALCULATED")
        self.assertEqual(result["evidence_class"], "DERIVED")
        self.assertAlmostEqual(result["lambda"], 0.01, delta=0.004)
        self.assertGreater(result["r_squared"], 0.5)
        self.assertEqual(result["observations"], 119)
        self.assertEqual(result["provenance"]["provider"], "binance-public")
        few = cc.trade_level_kyle_from_prints(trades[:10])
        self.assertEqual(few["status"], "UNAVAILABLE")
        with patch("app.public_data_backups.binance_aggtrades", side_effect=RuntimeError("down")):
            down = cc.fetch_trade_level_kyle("BTCUSDT", limit=1000)
        self.assertEqual(down["status"], "UNAVAILABLE")
        self.assertIn("unavailable", down["reason"])

    def test_bucketed_kyle_pagination_and_aggregation(self):
        from app.public_data_backups import AggTradePrint
        from datetime import timedelta as _td
        rng = np.random.default_rng(12)
        base = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
        lam = 0.002
        level = 100.0
        trades, agg_id = [], 0
        for bucket in range(45):
            signed_target = float(rng.normal(0, 10))
            level += lam * signed_target
            # Three prints realizing signed_target: split sign by taker side.
            remaining = signed_target
            for part in range(3):
                qty_signed = remaining / (3 - part) if part < 2 else remaining
                remaining -= qty_signed
                trades.append(AggTradePrint(
                    timestamp=base + _td(minutes=bucket, seconds=10 * (part + 1)),
                    price=level, quantity=abs(qty_signed) if qty_signed != 0 else 0.1,
                    is_buyer_maker=qty_signed < 0, agg_id=agg_id,
                ))
                agg_id += 1
        buckets = cc.aggregate_trade_buckets(trades, bucket_seconds=60)
        self.assertEqual(len(buckets), 43)  # first/last partial buckets excluded
        self.assertTrue(all(abs(b["signed_volume"]) >= 0 for b in buckets))
        result = cc.bucketed_kyle_from_buckets(buckets, {"provider": "binance-public"})
        self.assertEqual(result["status"], "CALCULATED")
        self.assertAlmostEqual(result["lambda"], lam, delta=0.0005)
        self.assertEqual(result["bucket_seconds"], 60)
        few = cc.bucketed_kyle_from_buckets(buckets[:10])
        self.assertEqual(few["status"], "UNAVAILABLE")
        self.assertIn("insufficient complete buckets", few["reason"])
        # Pagination: fake provider slices by from_id in 1000-print pages.
        many = []
        price = 100.0
        for i in range(2500):
            price += 0.0001 * ((i % 7) - 3)
            many.append(AggTradePrint(
                timestamp=base + _td(seconds=i * 2), price=price, quantity=1.0,
                is_buyer_maker=((i // 30) % 2 == 0), agg_id=i,
            ))
        def fake_page(symbol, limit=1000, from_id=None):
            if from_id is None:
                return many[-limit:], {"provider": "binance-public", "symbol": "BTCUSDT"}
            return many[from_id:from_id + limit], {"provider": "binance-public", "symbol": "BTCUSDT"}
        with patch("app.public_data_backups.binance_aggtrades", side_effect=fake_page):
            paged = cc.fetch_trade_level_kyle("BTCUSDT", bucket_seconds=60, pages=3)
        self.assertEqual(paged["provenance"]["trade_count"], 2500)
        self.assertEqual(paged["provenance"]["pages_requested"], 3)
        self.assertIn(paged["status"], ("CALCULATED", "UNAVAILABLE"))
        if paged["status"] == "UNAVAILABLE":
            self.assertIn("insufficient", paged["reason"])

    def test_universe_trade_level_kyle_wiring_and_isolation(self):
        from app.public_data_backups import AggTradePrint
        from datetime import timedelta as _td
        rng = np.random.default_rng(9)
        base = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
        price, trades = 100.0, []
        for i in range(80):
            buyer_maker = bool(rng.integers(0, 2))
            qty = float(rng.uniform(0.5, 2.0))
            price += 0.01 * (-qty if buyer_maker else qty)
            trades.append(AggTradePrint(
                timestamp=base + _td(seconds=i), price=price, quantity=qty,
                is_buyer_maker=buyer_maker, agg_id=i,
            ))
        ds = _dataset()
        def fake_fetch(symbol, limit=1000):
            if symbol == "BTCUSDT":
                return trades, {"provider": "binance-public", "symbol": "BTCUSDT"}
            raise RuntimeError("no tape")
        with patch.object(quant_data, "get_bars", return_value=ds), \
             patch("app.public_data_backups.binance_aggtrades", side_effect=fake_fetch):
            report = cc.calibrate_capacity_universe(
                [{"symbol": "BTCUSDT", "market_group": "crypto", "interval": "1d"},
                 {"symbol": "AAPL", "market_group": "us", "interval": "1d"}],
                n_boot=100, include_trade_level_kyle=True, trade_flow_limit=500,
            )
        by_symbol = {r["instrument"]: r for r in report["instruments"]}
        self.assertEqual(by_symbol["BTCUSDT"]["trade_level_kyle_lambda"]["status"], "CALCULATED")
        self.assertEqual(by_symbol["BTCUSDT"]["metric_classifications"]["trade_level_kyle_lambda"], "DERIVED")
        self.assertEqual(by_symbol["AAPL"]["trade_level_kyle_lambda"]["status"], "UNAVAILABLE")
        self.assertEqual(by_symbol["AAPL"]["status"], "CALIBRATED_RESEARCH_ESTIMATE")
        self.assertEqual(report["aggregates"]["instruments_with_trade_level_kyle"], 1)

    def test_model_comparison_block(self):
        ds = _dataset()
        result = cc.calibrate_instrument(ds, symbol="AAPL", n_boot=100)
        models = {m["model"]: m for m in result["model_comparison"]["models"]}
        self.assertEqual(set(models), {"square_root_impact", "almgren_chriss", "kyle_lambda"})
        self.assertEqual(models["square_root_impact"]["validation_status"], "UNVALIDATED_UNCALIBRATED_COEFFICIENTS")
        self.assertEqual(models["square_root_impact"]["evidence_class"], "ASSUMPTION")
        self.assertEqual(models["almgren_chriss"]["error_metrics"], "UNAVAILABLE")
        self.assertEqual(models["kyle_lambda"]["validation_status"], "UNAVAILABLE")
        self.assertEqual(models["kyle_lambda"]["evidence_class"], "UNAVAILABLE")
        calibrated = cc.calibrate_instrument(
            ds, symbol="AAPL", impact_observations=self._execution_prints(true_k=1.7), n_boot=100,
        )
        sqrt_model = next(m for m in calibrated["model_comparison"]["models"] if m["model"] == "square_root_impact")
        self.assertIn(sqrt_model["validation_status"], ("VALIDATED", "PARTIALLY_VALIDATED"))
        self.assertIsInstance(sqrt_model["error_metrics"], dict)
        self.assertGreater(sqrt_model["sample_size"], 0)
        self.assertTrue(sqrt_model["estimator_comparison"]["stable_within_factor_1_5"])

    def test_insufficient_execution_prints_keep_coefficient_uncalibrated(self):
        few = cc.calibrate_square_root_coefficient(self._execution_prints(n=12), n_boot=100)
        self.assertEqual(few["status"], "INSUFFICIENT_DATA")
        self.assertEqual(few["coefficient_classification"], "ASSUMPTION")
        none = cc.calibrate_square_root_coefficient(None, n_boot=100)
        self.assertEqual(none["status"], "UNVALIDATED_UNCALIBRATED_COEFFICIENTS")
        ds = _dataset()
        a = cc.calibrate_instrument(ds, symbol="AAPL", impact_observations=self._execution_prints(true_k=1.2), n_boot=100)
        b = cc.calibrate_instrument(ds, symbol="AAPL", impact_observations=self._execution_prints(true_k=2.6), n_boot=100)
        self.assertNotAlmostEqual(
            a["derived_estimates"]["impact"]["square_root_impact"][2]["relative_impact_bps"],
            b["derived_estimates"]["impact"]["square_root_impact"][2]["relative_impact_bps"], places=4,
        )
        self.assertEqual(a["derived_estimates"]["impact"]["almgren_chriss"]["calibration_status"],
                         "UNVALIDATED_UNCALIBRATED_COEFFICIENTS")

    def test_participation_sensitivity_and_residual_diagnostics(self):
        ds = _dataset()
        result = cc.calibrate_instrument(ds, symbol="AAPL", impact_observations=self._execution_prints(), n_boot=100)
        rows = result["derived_estimates"]["impact"]["square_root_impact"]
        self.assertEqual([r["participation_rate"] for r in rows], list(cc.PARTICIPATION_LEVELS))
        bps = [r["relative_impact_bps"] for r in rows]
        self.assertTrue(all(x < y for x, y in zip(bps, bps[1:])))
        self.assertIn("residual_diagnostics", result["derived_estimates"]["impact"]["square_root_coefficient_calibration"])
        self.assertTrue(all(r["classification"] == "MODEL_ESTIMATE" for r in rows))

    def test_almgren_chriss_parameter_sensitivity(self):
        ds = _dataset()
        result = cc.calibrate_instrument(ds, symbol="AAPL", n_boot=100)
        sens = result["derived_estimates"]["impact"]["almgren_chriss"]["parameter_sensitivity"]
        names = {s["scenario"] for s in sens["scenarios"]}
        self.assertTrue({"baseline", "low_eta", "high_eta", "short_horizon", "long_horizon"} <= names)
        self.assertGreater(sens["max_total_cost"], sens["min_total_cost"])
        self.assertGreaterEqual(sens["stability_ratio"], 1.0)
        self.assertTrue(all(math.isfinite(s["total_estimated_cost"]) for s in sens["scenarios"]))
        high_ra = microstructure.almgren_chriss(
            shares=2_000_000, daily_volume=10_000_000, volatility=0.02,
            eta=0.0001, gamma=0.000001, risk_aversion=1e7, horizon_days=5.0, slices=10,
        )
        self.assertTrue(all(math.isfinite(v) for v in high_ra["schedule_shares"]))
        self.assertTrue(math.isfinite(high_ra["total_estimated_cost"]))

    def test_kyle_lambda_input_eligibility(self):
        ds = _dataset()
        result = cc.calibrate_instrument(ds, symbol="AAPL", n_boot=100)
        self.assertIsNone(result["observed"]["kyle_lambda"])
        self.assertTrue(any("signed order flow" in u["reason"] for u in result["unavailable_measurements"]))
        rng = np.random.default_rng(9)
        flow = rng.normal(0, 500, len(ds["returns"])).tolist()
        eligible = cc.calibrate_instrument(ds, symbol="AAPL", signed_order_flow=flow, n_boot=100)
        self.assertIsNotNone(eligible["observed"]["kyle_lambda"])

    def test_walk_forward_leakage_prevention_and_small_holdout(self):
        ds = _dataset(n=100)
        returns = np.asarray(ds["returns"], dtype=float)
        wf = cc.walk_forward_volatility_validation(returns, min_train=30, step=5, n_boot=100, seed=7)
        self.assertGreaterEqual(wf["windows"], 3)
        self.assertTrue(wf["lookahead_guard"])
        # A deterministic future-only shift must not affect earlier windows' predictions.
        original = wf["details"][0]["predicted_daily_volatility"]
        mutated = returns.copy()
        mutated[-5:] = 5.0
        wf2 = cc.walk_forward_volatility_validation(mutated, min_train=30, step=5, n_boot=100, seed=7)
        self.assertAlmostEqual(original, wf2["details"][0]["predicted_daily_volatility"], places=12)
        small = cc.walk_forward_volatility_validation(returns[:35], min_train=30, step=5)
        self.assertEqual(small["status"], "INSUFFICIENT_DATA")

    def test_approximate_fdr_excludes_small_samples(self):
        ds = _dataset(n=40)
        report = cc.calibrate_capacity_universe(
            [{"symbol": "AAPL", "market_group": "us", "interval": "1d", "limit": 40}], n_boot=100,
        )
        row = report["instruments"][0]
        self.assertEqual(row["status"], "UNAVAILABLE")
        with patch.object(quant_data, "get_bars", return_value=_dataset()):
            big = cc.calibrate_capacity_universe(
                [{"symbol": "AAPL", "market_group": "us", "interval": "1d"}], n_boot=100,
            )
        fdr = big["multiple_testing_control"]
        self.assertEqual(fdr["method"], "benjamini_hochberg")
        self.assertEqual(fdr["tests_entered"], len(big["instruments"][0]["fdr_tests"]))
        self.assertTrue(fdr["p_value_methods"])


class UniverseAggregationTests(unittest.TestCase):
    def test_discovery_dedup_invalid_and_coverage_stats(self):
        with patch.object(quant_data, "available_market_symbols", return_value={
            "market_groups": {
                "us": [{"symbol": "AAPL", "status": "HISTORICAL", "source": "yahoo-us-equities"}],
                "crypto": [{"symbol": "BTCUSDT", "status": "HISTORICAL"}],
            }, "data_status": "verified_five_market_pipeline",
        }):
            specs, disc = cc.discover_capacity_universe(max_symbols=25)
        self.assertEqual(disc["total_discovered"], 2)
        self.assertEqual(disc["duplicate_discovered"], [])
        with patch.object(quant_data, "available_market_symbols", return_value={
            "market_groups": {
                "us": [{"symbol": "AAPL", "status": "HISTORICAL", "source": "yahoo-us-equities"},
                       {"symbol": "aapl", "status": "HISTORICAL"},
                       {"symbol": "BAD SYMBOL", "status": "HISTORICAL"}],
                "crypto": [{"symbol": "BTCUSDT", "status": "HISTORICAL"}],
            }, "data_status": "verified_five_market_pipeline",
        }):
            specs2, disc2 = cc.discover_capacity_universe()
        self.assertEqual([s["symbol"] for s in specs2], ["AAPL", "BTCUSDT"])
        self.assertEqual(disc2["duplicate_discovered"][0]["instrument"], "AAPL")
        self.assertEqual(disc2["invalid_discovered"][0]["instrument"], "BAD SYMBOL")

    def test_mixed_availability_duplicates_and_isolation(self):
        datasets = {"AAPL": _dataset(seed=7), "MSFT": _dataset(seed=19, symbol="MSFT")}
        specs = [
            {"symbol": "AAPL", "market_group": "us", "interval": "1d"},
            {"symbol": "AAPL", "market_group": "us", "interval": "1d"},
            {"symbol": "MSFT", "market_group": "us", "interval": "1d"},
            {"symbol": "EURUSD", "market_group": "forex", "interval": "1d"},
            {"symbol": "BAD!", "market_group": "us", "interval": "1d"},
        ]
        with patch.object(quant_data, "get_bars", side_effect=lambda sym, *a, **k: datasets[sym] if sym in datasets else {"bars": []}), \
             patch("app.market_store.store_batch", side_effect=AssertionError("must not write")):
            report = cc.calibrate_capacity_universe(specs, n_boot=100, seed=42)
        self.assertEqual(report["instruments_calibrated"], 2)
        self.assertEqual(report["coverage"]["total_instruments_discovered"], 5)
        self.assertEqual(report["coverage"]["instruments_eligible_for_calibration"], 2)
        self.assertEqual(report["coverage"]["instruments_excluded"], 3)
        self.assertEqual(report["coverage"]["instruments_insufficient_samples"], 1)
        self.assertEqual(report["coverage"]["instruments_with_walk_forward"], 2)
        reasons = [e["reason"] for e in report["coverage"]["excluded_instruments"]]
        self.assertTrue(any("duplicate" in r for r in reasons))
        self.assertTrue(any("invalid instrument identifier" in r for r in reasons))
        self.assertEqual(report["aggregates"]["sample_size"], 2)
        self.assertEqual(report["aggregates"]["instruments_with_verified_volume"], 2)
        for row in report["instruments"]:
            if row["status"] == "CALIBRATED_RESEARCH_ESTIMATE":
                self.assertEqual(row["provenance"]["provider_symbols"], ["AAPL"] if row["instrument"] == "AAPL" else ["MSFT"])
                self.assertIsNotNone(row["provenance"]["event_timestamp_start"])
                self.assertIsNotNone(row["provenance"]["retrieval_timestamp"])
                self.assertIn(row["capacity_disclaimer"], cc.CAPACITY_DISCLAIMER)

    def test_fdr_ties_invalid_p_values_small_samples_and_bootstrap_seed(self):
        tests = [
            {"instrument": "A", "test": "t1", "p_value": 0.02, "method": "permutation", "sample_adequate": True},
            {"instrument": "B", "test": "t1", "p_value": 0.02, "method": "permutation", "sample_adequate": True},
            {"instrument": "C", "test": "t1", "p_value": 0.001, "method": "asymptotic", "sample_adequate": True},
            {"instrument": "D", "test": "t1", "p_value": 0.01, "method": "asymptotic", "sample_adequate": False},
            {"instrument": "E", "test": "t1", "p_value": None, "sample_adequate": True},
            {"instrument": "F", "test": "t1", "p_value": 1.4, "sample_adequate": True},
            {"instrument": "G", "test": "t1", "p_value": float("nan"), "sample_adequate": True},
            {"instrument": "H", "test": "t1", "p_value": True, "sample_adequate": True},
        ]
        fdr, eligible, excluded = cc._apply_fdr_family(tests, alpha=0.05)
        self.assertEqual(fdr["tests_entered"], 3)
        self.assertEqual(fdr["tests_excluded"], 5)
        self.assertEqual(fdr["tests_excluded_insufficient_sample"], 1)
        self.assertEqual(fdr["tests_excluded_invalid_p_value"], 4)
        qs = [t["q_value"] for t in sorted(eligible, key=lambda x: x["p_value"])]
        self.assertEqual(qs, [0.003, 0.02, 0.02])
        self.assertEqual(fdr["discoveries"], 3)
        self.assertEqual(len(fdr["eligible_tests"]), 3)
        self.assertEqual(len(fdr["excluded_tests"]), 5)
        self.assertTrue(all(t["q_value"] is None for t in excluded))
        ds = _dataset()
        a = cc.calibrate_instrument(ds, symbol="AAPL", n_boot=200, seed=123)
        b = cc.calibrate_instrument(ds, symbol="AAPL", n_boot=200, seed=123)
        self.assertEqual(a["observed"]["volume"]["bootstrap_ci_95"], b["observed"]["volume"]["bootstrap_ci_95"])
        self.assertEqual(a["walk_forward_volatility_validation"]["ratio_bootstrap_ci_95"],
                         b["walk_forward_volatility_validation"]["ratio_bootstrap_ci_95"])

    def test_autocorrelation_aware_ci_and_parameter_bounds(self):
        ds = _dataset()
        result = cc.calibrate_instrument(ds, symbol="AAPL", n_boot=100, seed=7)
        ci = result["observed"]["volume"]["bootstrap_ci_95"]
        self.assertTrue(ci["method"] == "iid_percentile_bootstrap" or
                        ci["method"].startswith("percentile_bootstrap_of_non_overlapping_block_means_block_"))
        self.assertEqual(ci["seed"], 7)
        self.assertTrue(any("permutation" in t["method"] and "autocorrelation" in t["test"] for t in result["tests"]))
        with self.assertRaises(cc.CapacityDataError):
            cc.validate_universe_parameters(eta=float("inf"), gamma=1e-6, risk_aversion=1e6,
                                            n_boot=100, seed=1, fdr_alpha=0.05)
        with self.assertRaises(cc.CapacityDataError):
            cc.validate_universe_parameters(eta=1e-4, gamma=1e-6, risk_aversion=1e6,
                                            n_boot=10, seed=1, fdr_alpha=0.05)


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

    def test_universe_endpoint_discovery_and_bounded_requests(self):
        ds = _dataset()
        with patch.object(quant_data, "available_market_symbols", return_value={
            "market_groups": {"us": [{"symbol": "AAPL", "status": "HISTORICAL", "source": "yahoo-us-equities"}]},
            "data_status": "verified_five_market_pipeline",
        }), patch.object(quant_data, "get_bars", return_value=ds):
            res = self.client.post("/api/research/capacity/calibrate",
                                   json={"max_symbols": 10, "allow_provider_fetch": True, "n_boot": 100})
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["coverage"]["total_instruments_discovered"], 1)
        self.assertEqual(body["instruments_calibrated"], 1)
        self.assertEqual(body["instruments"][0]["provenance"]["provider"], "yahoo-us-equities")
        self.assertIn("coverage", body)
        self.assertIn("aggregates", body)
        bounded = self.client.post("/api/research/capacity/calibrate", json={"n_boot": 100_000})
        self.assertEqual(bounded.status_code, 422)
        bounded2 = self.client.post("/api/research/capacity/calibrate", json={"fdr_alpha": 0.9})
        self.assertEqual(bounded2.status_code, 422)
        bounded3 = self.client.post("/api/research/capacity/calibrate", json={"instruments": [{} for _ in range(30)]})
        self.assertEqual(bounded3.status_code, 422)
        trade_bound = self.client.post("/api/research/capacity/calibrate", json={"trade_flow_limit": 5000})
        self.assertEqual(trade_bound.status_code, 422)
        bucket_bound = self.client.post("/api/research/capacity/calibrate", json={"trade_bucket_seconds": 1})
        self.assertEqual(bucket_bound.status_code, 422)
        pages_bound = self.client.post("/api/research/capacity/calibrate", json={"trade_window_pages": 99})
        self.assertEqual(pages_bound.status_code, 422)

    def test_capacity_series_bounds(self):
        too_many_flow = self.client.post("/api/research/capacity/calibrate", json={
            "instruments": [{"symbol": "AAPL", "market_group": "us"}],
            "signed_flow_by_symbol": {"AAPL": [0.0] * (cc.MAX_SERIES_OBSERVATIONS + 1)},
        })
        self.assertEqual(too_many_flow.status_code, 422)
        too_many_book = self.client.post("/api/research/capacity/calibrate", json={
            "instruments": [{"symbol": "AAPL", "market_group": "us"}],
            "order_book_by_symbol": {"AAPL": [{"bids": [[1, 1]], "asks": [[2, 1]]}] * (cc.MAX_ORDER_BOOK_SNAPSHOTS + 1)},
        })
        self.assertEqual(too_many_book.status_code, 422)
        with self.assertRaises(cc.CapacityDataError):
            cc.calibrate_capacity_universe(
                [{"symbol": "AAPL", "market_group": "us", "interval": "1d"}],
                signed_flow_by_symbol={"AAPL": [0.0] * (cc.MAX_SERIES_OBSERVATIONS + 1)},
                n_boot=100,
            )


if __name__ == "__main__":
    unittest.main()
