"""Phase 2 tests: verified data integration, model improvements and exports."""
import json
import math
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.quant_research import data as quant_data
from app.quant_research import microstructure, options, stat_arb, stochastic
from app.quant_research.exports import build_research_report
from app.quant_research.foundation import QuantResearchError


def _bars(n=30, *, status="HISTORICAL", source="yahoo-us-equities", currency="USD", unit="USD per share", start=None):
    base = start or datetime(2026, 10, 1, tzinfo=timezone.utc)
    rows = []
    for i in range(n):
        price = 100.0 + i * 0.5
        ts = base + timedelta(days=i)
        rows.append({
            "timestamp": ts.isoformat().replace("+00:00", "Z"),
            "retrieved_at": (ts + timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
            "open": price - 0.2, "high": price + 0.4, "low": price - 0.5, "close": price,
            "volume": 1000 + i, "status": status, "source": source,
            "currency": currency, "unit": unit,
        })
    return {"symbol": "AAPL", "interval": "1d", "count": n, "bars": rows}


class VerifiedDataTests(unittest.TestCase):
    def test_normalizes_verified_bars_and_preserves_provenance(self):
        result = quant_data.normalize_historical_bars(_bars(), symbol="AAPL", interval="1d", min_observations=20)
        self.assertEqual(result["data_classification"], "HISTORICAL_VERIFIED_PROVIDER")
        self.assertEqual(result["provenance"]["provider_source"], "yahoo-us-equities")
        self.assertEqual(result["provenance"]["status"], "HISTORICAL")
        self.assertEqual(result["provenance"]["currency"], "USD")
        self.assertEqual(len(result["closes"]), 30)
        self.assertEqual(len(result["returns"]), 29)
        self.assertEqual(result["diagnostics"]["missing_candles"], 0)
        self.assertAlmostEqual(result["returns"][0], 0.5 / 100.0, places=8)

    def test_rejects_unavailable_stale_insufficient_and_status_conversion(self):
        with self.assertRaises(quant_data.QuantDataUnavailable):
            quant_data.normalize_historical_bars({"bars": []}, symbol="AAPL", interval="1d")
        with self.assertRaises(quant_data.QuantDataUnavailable):
            quant_data.normalize_historical_bars(_bars(n=5), symbol="AAPL", interval="1d", min_observations=20)
        with self.assertRaises(quant_data.QuantDataUnavailable):
            quant_data.normalize_historical_bars(_bars(), symbol="AAPL", interval="1d", max_age_seconds=60)
        stale_status = _bars(status="UNAVAILABLE")
        with self.assertRaises(quant_data.QuantDataUnavailable):
            quant_data.normalize_historical_bars(stale_status, symbol="AAPL", interval="1d")
        delayed = _bars(status="DELAYED")
        with self.assertRaises(quant_data.QuantDataUnavailable):
            quant_data.normalize_historical_bars(delayed, symbol="AAPL", interval="1d")
        self.assertEqual(quant_data.normalize_historical_bars(delayed, symbol="AAPL", interval="1d", attested_sources=("yahoo-us-equities",))["provenance"]["status"], "ATTESTED_DELAYED")

    def test_rejects_missing_or_invalid_retrieval_timestamp(self):
        payload = _bars(n=25)
        del payload["bars"][0]["retrieved_at"]
        with self.assertRaisesRegex(quant_data.QuantDataUnavailable, "missing retrieval timestamp"):
            quant_data.normalize_historical_bars(payload, symbol="AAPL", interval="1d", min_observations=20)

        payload = _bars(n=25)
        payload["bars"][0]["retrieved_at"] = "not-a-timestamp"
        with self.assertRaisesRegex(quant_data.QuantDataUnavailable, "invalid ISO-8601"):
            quant_data.normalize_historical_bars(payload, symbol="AAPL", interval="1d", min_observations=20)

    def test_rejects_duplicates_gaps_and_metadata_mismatch(self):
        payload = _bars(n=25)
        payload["bars"].append(dict(payload["bars"][0]))
        with self.assertRaises(quant_data.QuantDataUnavailable):
            quant_data.normalize_historical_bars(payload, symbol="AAPL", interval="1d", min_observations=20)
        gap = _bars(n=25)
        del gap["bars"][10]
        result = quant_data.normalize_historical_bars(gap, symbol="AAPL", interval="1d", min_observations=20)
        self.assertGreaterEqual(result["diagnostics"]["missing_candles"], 1)
        with self.assertRaises(quant_data.QuantDataUnavailable):
            quant_data.normalize_historical_bars(_bars(), symbol="AAPL", interval="1d", expected_currency="INR")
        with self.assertRaises(quant_data.QuantDataUnavailable):
            quant_data.normalize_historical_bars(_bars(), symbol="AAPL", interval="1d", expected_units="USD per barrel")

    def test_provider_failure_never_falls_back_to_synthetic(self):
        with patch.object(quant_data, "get_bars", side_effect=RuntimeError("db offline")):
            with self.assertRaises(quant_data.QuantDataUnavailable):
                quant_data.load_verified_history(symbol="AAPL", interval="1d")

    def test_available_market_symbols_uses_five_market_pipeline(self):
        result = quant_data.available_market_symbols(["us", "crypto"])
        self.assertIn("us", result["market_groups"])
        self.assertIn("crypto", result["market_groups"])


    def test_read_only_provider_fetch_normalizes_without_db_write(self):
        from app.market_data import DataStatus, MarketDataBatch, OHLCVBar
        rows = _bars()["bars"]
        batch = MarketDataBatch(
            symbol="AAPL", interval="1d", status=DataStatus.HISTORICAL,
            source="yahoo-us-equities",
            retrieved_at=datetime.now(timezone.utc),
            bars=[OHLCVBar(
                timestamp=datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00")),
                open=r["open"], high=r["high"], low=r["low"], close=r["close"], volume=r["volume"],
            ) for r in rows],
        )
        with patch.object(quant_data, "get_bars", return_value={"bars": []}), \
             patch("app.four_market_bars._yahoo_bars", return_value=batch) as fetch, \
             patch("app.market_store.store_batch", side_effect=AssertionError("must not write")):
            result = quant_data.load_verified_history(
                symbol="AAPL", interval="1d", market_group="us", allow_provider_fetch=True,
            )
        self.assertEqual(result["data_origin"], "read_only_provider_fetch_no_db_write")
        self.assertEqual(result["provenance"]["status"], "HISTORICAL")
        self.assertEqual(result["provenance"]["currency"], "USD")
        self.assertEqual(fetch.call_count, 1)

    def test_provider_fetch_failure_never_substitutes_synthetic(self):
        with patch.object(quant_data, "get_bars", return_value={"bars": []}), \
             patch("app.four_market_bars._yahoo_bars", side_effect=RuntimeError("upstream down")):
            with self.assertRaises(quant_data.QuantDataUnavailable):
                quant_data.load_verified_history(
                    symbol="AAPL", interval="1d", market_group="us", allow_provider_fetch=True,
                )


class ModelImprovementTests(unittest.TestCase):
    def test_fdr_control_and_s_score_integration(self):
        p = [0.001, 0.02, 0.04, 0.3, 0.8]
        fdr = stat_arb.benjamini_hochberg_fdr(p, alpha=0.05)
        self.assertEqual(len(fdr["q_values"]), 5)
        self.assertLessEqual(fdr["q_values"][0], fdr["q_values"][-1])
        self.assertGreaterEqual(fdr["discoveries"], 1)
        spread = np.random.default_rng(3).normal(0, 1, 60)
        s = stat_arb.ou_s_score(spread, window=20)
        self.assertIn("multiple_testing_control", s)
        valid_scores = [v for v in s["scores"] if v is not None]
        self.assertIn("cost_sensitivity", stat_arb.turnover_penalized_sizing(
            valid_scores, np.diff(spread[:len(valid_scores) + 1]) / 100, cost_bps=5, no_trade_band=0.5))

    def test_pca_rejects_zero_variance(self):
        flat = np.ones((20, 3))
        with self.assertRaises(QuantResearchError):
            stat_arb.pca_residual_portfolio(flat, n_components=1)

    def test_cir_exact_positive_paths_even_outside_feller(self):
        result = stochastic.cox_ingersoll_ross_process(
            initial=0.05, kappa=2.0, theta=0.05, sigma=0.8, steps=500, paths=400, seed=21,
        )
        self.assertEqual(result["scheme"], "exact_noncentral_chi_square")
        self.assertFalse(result["feller_condition_satisfied"])
        self.assertTrue(all(v >= 0 for v in result["final_sample"]))
        self.assertAlmostEqual(result["mean_terminal"], result["theoretical_terminal_mean"], delta=0.02)

    def test_implied_volatility_inversion_and_realized_volatility(self):
        g = options.black_scholes_greeks(100, 100, 1.0, 0.03, 0.27)
        inv = options.implied_volatility_from_price(g["price"], 100, 100, 1.0, 0.03)
        self.assertAlmostEqual(inv["implied_volatility"], 0.27, places=6)
        self.assertLess(abs(inv["price_residual"]), 1e-6)
        returns = np.random.default_rng(5).normal(0, 0.012, 500)
        rv = options.realized_volatility_from_returns(returns)
        self.assertAlmostEqual(rv["annualized_realized_volatility"], np.std(returns, ddof=1) * math.sqrt(252), places=8)
        with self.assertRaises(QuantResearchError):
            options.implied_volatility_from_price(2.0, 100, 100, 1.0, 0.03)

    def test_microstructure_parameter_sensitivities(self):
        ac = microstructure.almgren_chriss(shares=1000, daily_volume=100000, volatility=0.02, eta=0.0001, gamma=0.000001, risk_aversion=1e6)
        self.assertEqual(len(ac["parameter_sensitivity"]["risk_aversion"]), 4)
        self.assertTrue(ac["assumptions"])
        av = microstructure.avellaneda_stoikov(100, 0.3, 2, 1.0, 10, 1.0)
        self.assertEqual(len(av["inventory_sensitivity"]), 4)
        self.assertTrue(av["assumptions"])
        sq = microstructure.square_root_impact(order_shares=1000, average_daily_volume=100000, daily_volatility=0.02)
        self.assertEqual(len(sq["participation_sensitivity"]), 5)


class ExportAndApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_json_csv_pdf_exports_contain_required_metadata(self):
        result = {"method": "ou_mean_reversion", "generated_at": "2026-12-01T00:00:00Z",
                  "kappa": 2.0, "limitations": ["educational only"]}
        dataset = quant_data.normalize_historical_bars(_bars(), symbol="AAPL", interval="1d", min_observations=20)
        for fmt, media in (("json", "application/json"), ("csv", "text/csv"), ("pdf", "application/pdf")):
            content, media_type, filename = build_research_report(result, dataset=dataset, fmt=fmt)
            self.assertTrue(media_type.startswith(media))
            self.assertIn("ou_mean_reversion", filename)
            self.assertGreater(len(content), 100)
            if fmt == "json":
                d = json.loads(content)
                self.assertEqual(d["provider"], "yahoo-us-equities")
                self.assertEqual(d["data_classification"], "HISTORICAL_VERIFIED_PROVIDER")
                self.assertTrue(d["observation_period"]["start"])
                self.assertTrue(d["retrieval_timestamp"])
                self.assertEqual(d["model_version"], "quant-research-2.0.0")
            if fmt == "pdf":
                self.assertTrue(content.startswith(b"%PDF-1.4"))
                self.assertTrue(content.rstrip().endswith(b"%%EOF"))
                self.assertIn(b"MARKET MIND AI", content)
        charted, _, _ = build_research_report(
            {"method": "chart_model", "mean_path": [1, 2, 3, 4, 5]},
            dataset=dataset, fmt="pdf",
        )
        self.assertIn(b"(Computed research series) Tj", charted)

    def test_dataset_and_export_api_routes(self):
        with patch.object(quant_data, "get_bars", return_value=_bars()):
            res = self.client.get("/api/quant/datasets/history?symbol=AAPL&interval=1d&min_observations=20")
            self.assertEqual(res.status_code, 200)
            dataset = res.json()
        out = self.client.post("/api/quant/export", json={"result": {"method": "test_model"}, "dataset": dataset, "format": "json"})
        self.assertEqual(out.status_code, 200)
        self.assertIn("attachment", out.headers.get("content-disposition", ""))
        self.assertEqual(json.loads(out.content)["provider"], "yahoo-us-equities")
        with patch.object(quant_data, "get_bars", return_value={"bars": []}):
            missing = self.client.get("/api/quant/datasets/history?symbol=AAPL&interval=1d")
            self.assertEqual(missing.status_code, 503)
            self.assertNotIn("API_TOKEN", missing.text)

    def test_history_query_bounds_and_dataset_spec_validation(self):
        for url, expected in (
            ("/api/quant/datasets/history?symbol=AAPL&interval=5m", 422),
            ("/api/quant/datasets/history?symbol=BAD%20SYMBOL&interval=1d", 422),
            ("/api/quant/datasets/history?symbol=AAPL&interval=1d&limit=30&min_observations=100", 422),
            ("/api/quant/datasets/history?symbol=AAPL&interval=1d&max_age_seconds=-5", 422),
            ("/api/quant/datasets/history?symbol=AAPL&interval=1d&market_group=moon", 422),
            ("/api/quant/datasets?markets=moon", 400),
        ):
            res = self.client.get(url)
            self.assertEqual(res.status_code, expected, msg=url)
        bad_run = self.client.post("/api/quant/run", json={
            "objective": "test dataset bounds", "payload": {},
            "dataset": {"symbol": "AAPL", "limit": "not-a-number"},
        })
        self.assertEqual(bad_run.status_code, 400)
        self.assertIn("limit", bad_run.json()["detail"])

    def test_api_authorization_dependency_and_no_credential_leakage(self):
        with patch("app.quant_research.orchestration.list_capabilities", return_value={"capabilities": []}):
            caps = self.client.get("/api/quant/capabilities")
            self.assertEqual(caps.status_code, 200)
            self.assertNotIn("MARKET_MIND_API_TOKEN", caps.text)

    def test_quant_endpoints_fail_closed_when_deployment_auth_enabled(self):
        token = "q" * 48
        with patch.dict(os.environ, {"API_AUTH_REQUIRED": "true", "API_AUTH_TOKEN": token}):
            missing = self.client.get("/api/quant/datasets")
            self.assertEqual(missing.status_code, 401)
            wrong_get = self.client.get("/api/quant/datasets", headers={"Authorization": "Bearer wrong-token"})
            self.assertEqual(wrong_get.status_code, 401)
            wrong_post = self.client.post(
                "/api/quant/export",
                json={"result": {"method": "x"}, "format": "json"},
                headers={"Authorization": "Bearer wrong-token"},
            )
            self.assertIn(wrong_post.status_code, (401, 403))
            self.assertNotIn(token, wrong_get.text + wrong_post.text)
            allowed = self.client.get("/api/quant/capabilities", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(allowed.status_code, 200)


if __name__ == "__main__":
    unittest.main()
