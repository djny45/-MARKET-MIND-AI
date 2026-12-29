"""Validation tests for the Monte Carlo trade-scenario intelligence engine."""
import json
import math
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.quant_research import data as quant_data
from app.quant_research import scenario_engine as se
from app.quant_research.scenario_engine import ScenarioValidationError
from app.quant_research.exports import build_research_report
from app.workers import list_workers


def _returns(seed=7, n=160, sigma=0.012, mu=0.0003):
    return np.random.default_rng(seed).normal(mu, sigma, n)


class SimulationModelTests(unittest.TestCase):
    def test_all_models_deterministic_and_probability_budget(self):
        r = _returns()
        for model in se.ALLOWED_MODELS:
            with self.subTest(model=model):
                a = se.evaluate_scenario(r, instrument="BTCUSD", model=model, n_simulations=1000,
                                         horizons=[10, 20], seed=99, sensitivity=False, audit=False)
                b = se.evaluate_scenario(r, instrument="BTCUSD", model=model, n_simulations=1000,
                                         horizons=[10, 20], seed=99, sensitivity=False, audit=False)
                self.assertEqual(a["horizon_results"], b["horizon_results"])
                self.assertEqual(a["simulation_id"], b["simulation_id"])
                for h in a["horizon_results"]:
                    total = h["tp_probability"] + h["sl_probability"] + h["neither_probability"] + h["ambiguous_gap_probability"]
                    self.assertAlmostEqual(total, 1.0, places=8)
                    ci = h["confidence_intervals_95"]["tp_probability"]
                    self.assertLessEqual(ci["lower"], h["tp_probability"])
                    self.assertGreaterEqual(ci["upper"], h["tp_probability"])
                    self.assertGreaterEqual(h["expected_shortfall_95"] + 1e-9, h["return_percentiles"]["1"])
                    self.assertGreaterEqual(min(h["max_drawdown_percentiles"].values()), 0.0)

    def test_monte_carlo_convergence_to_expected_drift(self):
        r = _returns(n=200, sigma=0.01, mu=0.001)
        small = se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=1000, horizons=[20],
                                     model="gbm", seed=123, sensitivity=False, audit=False)
        large = se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=10000, horizons=[20],
                                     model="gbm", seed=123, sensitivity=False, audit=False)
        theoretical = math.exp(0.001 * 20) - 1.0
        self.assertLess(abs(large["horizon_results"][0]["expected_return"] - theoretical),
                        abs(small["horizon_results"][0]["expected_return"] - theoretical) + 0.02)

    def test_extreme_volatility_and_cost_sensitivity(self):
        r = _returns(n=100, sigma=0.01)
        calm = se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=1000, horizons=[20],
                                    volatility_multiplier=0.2, tp_pct=1, sl_pct=1, cost_bps=0,
                                    sensitivity=False, audit=False)
        storm = se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=1000, horizons=[20],
                                     volatility_multiplier=5.0, tp_pct=1, sl_pct=1, cost_bps=0,
                                     sensitivity=False, audit=False)
        self.assertGreater(storm["horizon_results"][0]["tp_probability"] + storm["horizon_results"][0]["sl_probability"], 0.9)
        self.assertGreater(calm["horizon_results"][0]["neither_probability"], storm["horizon_results"][0]["neither_probability"])
        cheap = se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=1000, horizons=[20],
                                     cost_bps=0, sensitivity=False, audit=False)
        costly = se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=1000, horizons=[20],
                                      cost_bps=50, sensitivity=True, audit=False)
        self.assertGreater(cheap["horizon_results"][0]["expected_return"], costly["horizon_results"][0]["expected_return"])
        self.assertEqual(len(costly["sensitivity"]["volatility"]), 4)
        self.assertEqual(len(costly["sensitivity"]["execution_cost"]), 3)

    def test_invalid_inputs_fail_closed(self):
        r = _returns(n=40)
        with self.assertRaises(se.QuantResearchError):
            se.evaluate_scenario(np.asarray([0.01, 0.02]), instrument="BTCUSD", audit=False)
        with self.assertRaises(se.ScenarioValidationError):
            se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=500, audit=False)
        with self.assertRaises(se.ScenarioValidationError):
            se.evaluate_scenario(r, instrument="BTCUSD", model="magic", audit=False)
        with self.assertRaises(se.ScenarioValidationError):
            se.evaluate_scenario(r, instrument="BTCUSD", tp_pct=-1, audit=False)
        with self.assertRaises(se.ScenarioValidationError):
            se.evaluate_scenario(r, instrument="BTCUSD", seed=-1, audit=False)


class TouchAndGapTests(unittest.TestCase):
    def test_tp_sl_ordering_and_ambiguous_gap(self):
        # Path 1: TP (102) reached at step 2; Path 2: SL (99) reached at step 1.
        paths = np.array([
            [1.0, 1.01, 1.025, 1.02],
            [1.0, 0.985, 0.995, 1.02],
        ])
        touch, outcome = se._first_touch_steps(paths, 100.0, 102.0, 99.0, "long")
        self.assertEqual(outcome[0], 1)
        self.assertEqual(touch[0], 2)
        self.assertEqual(outcome[1], 2)
        self.assertEqual(touch[1], 1)
        # Defensive ambiguity: overlapping/invalid barriers within one interval.
        _, ambiguous = se._first_touch_steps(
            np.array([[1.0, 1.05]]), 100.0, 102.0, 101.0, "long",
        )
        self.assertEqual(ambiguous[0], -1)

    def test_distribution_diagnostics_detect_fat_tails_and_dependence(self):
        r = _returns(n=160, sigma=0.012)
        gbm = se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=1000, horizons=[20],
                                   model="gbm", seed=31, sensitivity=False, audit=False)
        fat = se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=1000, horizons=[20],
                                   model="fat_tailed", student_t_df=4.0, seed=31,
                                   sensitivity=False, audit=False)
        garch = se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=1000, horizons=[20],
                                     model="volatility_clustering", seed=31,
                                     sensitivity=False, audit=False)
        self.assertGreater(fat["simulation"]["distribution_diagnostics"]["excess_kurtosis"],
                           gbm["simulation"]["distribution_diagnostics"]["excess_kurtosis"] + 2.0)
        self.assertGreater(garch["simulation"]["distribution_diagnostics"]["lag1_squared_return_autocorrelation"],
                           gbm["simulation"]["distribution_diagnostics"]["lag1_squared_return_autocorrelation"] + 0.01)

        rng = np.random.default_rng(19)
        ar = np.zeros(200)
        for i in range(1, ar.size):
            ar[i] = 0.6 * ar[i - 1] + 0.01 * rng.standard_normal()
        block = se.evaluate_scenario(ar, instrument="BTCUSD", n_simulations=1000, horizons=[20],
                                     model="block_bootstrap", block_size=10, seed=31,
                                     sensitivity=False, audit=False)
        self.assertGreater(block["simulation"]["distribution_diagnostics"]["lag1_return_autocorrelation"], 0.3)

    def test_short_direction_touch_order(self):
        paths = np.array([[1.0, 0.98, 0.99, 1.0], [1.0, 1.015, 0.98, 0.98]])
        _, outcome = se._first_touch_steps(paths, 100.0, 98.0, 101.5, "short")
        self.assertEqual(outcome[0], 1)
        self.assertEqual(outcome[1], 2)


class BayesianAndOrderFlowTests(unittest.TestCase):
    def test_bayesian_double_counting_guard(self):
        flow = {"footprint_delta": 0.8, "cvd": 0.8, "order_book_imbalance": 0.8,
                "volume_ratio": 0.5, "liquidity_depth": 0.5}
        one = se.bayesian_probability_update(base_tp_probability=0.5, order_flow=flow)
        duplicated = se.bayesian_probability_update(base_tp_probability=0.5, order_flow={**flow, "cvd": 0.8, "footprint_delta": 0.8})
        self.assertEqual(one["posterior_probability"], duplicated["posterior_probability"])
        self.assertIn("order_flow", one["correlation_groups"])
        self.assertEqual(one["double_counting_guard"], "correlated_signals_averaged_per_group_and_total_log_lr_bounded")

    def test_order_flow_unavailable_never_fabricated(self):
        summary = se.summarize_order_flow_evidence(None)
        self.assertEqual(summary["status"], "UNAVAILABLE")
        self.assertEqual(summary["evidence"]["footprint_status"], "UNAVAILABLE")
        rep = se.evaluate_scenario(_returns(), instrument="BTCUSD", n_simulations=1000,
                                   audit=False, sensitivity=False)
        self.assertEqual(rep["order_flow_integration"]["status"], "UNAVAILABLE")

    def test_liquidity_heatmap_evidence_reused(self):
        ohlcv = {
            "high": [100 + i * 0.2 + 0.5 for i in range(30)],
            "low": [100 + i * 0.2 - 0.5 for i in range(30)],
            "close": [100 + i * 0.2 for i in range(30)],
            "volume": [100 + (i % 5) * 20 for i in range(30)],
        }
        summary = se.summarize_order_flow_evidence({}, ohlcv=ohlcv)
        self.assertEqual(summary["components"]["liquidity_heatmap"],
                         "typical_price_per_bar_volume_assignment_ohlcv_approximation")
        self.assertIn("heatmap_poc_distance_pct", summary["evidence"])
        self.assertIn("heatmap_value_area_width_pct", summary["evidence"])
        bayes = se.bayesian_probability_update(base_tp_probability=0.5, order_flow=summary["evidence"])
        self.assertIn("heatmap_poc_distance_pct", bayes["correlation_groups"]["volume_liquidity"]["members"])

    def test_order_flow_reuses_existing_modules(self):
        trades = [
            {"price": 100.0, "quantity": 2.0, "timestamp": "2026-12-01T00:00:00Z", "aggressor_side": "buy"},
            {"price": 100.1, "quantity": 1.0, "timestamp": "2026-12-01T00:00:05Z", "aggressor_side": "sell"},
        ]
        flow = {
            "trades": trades, "price_tick": 0.1,
            "bids": [[99.9, 5.0], [99.8, 3.0]], "asks": [[100.1, 1.0], [100.2, 2.0]],
        }
        summary = se.summarize_order_flow_evidence(flow)
        self.assertEqual(summary["status"], "VERIFIED_EVIDENCE")
        self.assertIn("exchange_aggressor_trade_footprint_v1", summary["components"].values())
        self.assertIn("level2_depth_imbalance_v1", summary["components"].values())
        self.assertGreater(summary["evidence"]["order_book_imbalance"], 0)


class ValidationAndAgentTests(unittest.TestCase):
    def test_garch_params_validated(self):
        r = _returns(n=200)
        for bad in (
            {}, {"omega": 0.1}, {"omega": float("nan"), "alpha": 0.1, "beta": 0.8},
            {"omega": 0.1, "alpha": 0.6, "beta": 0.6},
            {"omega": "x", "alpha": 0.1, "beta": 0.8},
            {"omega": True, "alpha": 0.1, "beta": 0.8},
            "not-a-mapping",
        ):
            with self.assertRaises(ScenarioValidationError, msg=str(bad)):
                se.simulate_paths(r, model="volatility_clustering", n_simulations=1000,
                                  horizons=[5], seed=1, garch_params=bad)
        ok = se.simulate_paths(r, model="volatility_clustering", n_simulations=1000, horizons=[5],
                               seed=1, garch_params={"omega": 1e-6, "alpha": 0.1, "beta": 0.8})
        self.assertEqual(ok[1]["garch_params"]["alpha"], 0.1)

    def test_historical_out_of_sample_no_lookahead(self):
        r = _returns(n=200)
        in_sample, holdout = r[:140], r[140:]
        a = se.historical_out_of_sample_validation(in_sample, target=102, stop=99, direction="long",
                                                    horizon=20, holdout_returns=holdout)
        self.assertTrue(a["lookahead_guard"])
        self.assertEqual(a["realized"]["total"], 20)
        self.assertIn("survivorship_note", a)

    def test_agent_interface_all_550_profiles(self):
        rep = se.evaluate_scenario(_returns(), instrument="BTCUSD", n_simulations=1000,
                                   audit=False, sensitivity=False)
        profiles = list_workers()
        self.assertEqual(len(profiles), 550)
        for profile in profiles:
            agent = se.build_agent_scenario_report(profile["id"], rep)
            for field in ("simulation_id", "instrument", "scenario_count", "tp_probability",
                          "sl_probability", "expected_return", "risk_metrics",
                          "confidence_intervals", "data_provenance", "model_assumptions"):
                self.assertIn(field, agent)
        self.assertFalse(se.build_agent_scenario_report(profiles[0]["id"], rep)["autonomous_agent_execution_claimed"])
        with self.assertRaises(se.ScenarioValidationError):
            se.build_agent_scenario_report("unknown-agent", rep)

    def test_audit_log_records_version_and_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"MARKET_MIND_DB": tmp}):
                se.evaluate_scenario(_returns(n=40), instrument="BTCUSD", n_simulations=1000,
                                     horizons=[10], sensitivity=False, audit=True,
                                     provenance={"provider_source": "unit-test"})
            with open(os.path.join(tmp, "..", "mc_scenario_audit.jsonl")) as handle:
                lines = handle.read().strip().splitlines()
            self.assertIn(se.MODEL_VERSION, lines[-1])
            self.assertIn("unit-test", lines[-1])


    def test_lookahead_safe_split_and_calibration(self):
        r = _returns(n=200)
        holdout = r[120:]
        with_holdout = se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=1000,
                                            horizons=[60], tp_pct=1.0, sl_pct=0.8,
                                            out_of_sample_returns=holdout,
                                            sensitivity=False, audit=False)
        without = se.evaluate_scenario(r, instrument="BTCUSD", n_simulations=1000,
                                       horizons=[60], tp_pct=1.0, sl_pct=0.8,
                                       sensitivity=False, audit=False)
        self.assertTrue(with_holdout["simulation"]["lookahead_guard"]["holdout_excluded_from_simulation"])
        self.assertEqual(with_holdout["simulation"]["input_observations"], 120)
        self.assertNotEqual(with_holdout["simulation_id"], without["simulation_id"])
        calibration = with_holdout["out_of_sample_validation"]["calibration"]
        self.assertIn("tp_calibration_error", calibration)
        self.assertIn("sl_calibration_error", calibration)
        self.assertTrue(calibration["sample_adequate"])

    def test_scenario_report_exports_metadata(self):
        rep = se.evaluate_scenario(_returns(n=60), instrument="BTCUSD", n_simulations=1000,
                                   horizons=[10], sensitivity=False, audit=False)
        for fmt in ("json", "csv", "pdf"):
            content, _, _ = build_research_report(rep, fmt=fmt)
            self.assertGreater(len(content), 100)
            if fmt == "json":
                d = json.loads(content)
                self.assertEqual(d["model_version"], se.MODEL_VERSION)
                self.assertEqual(d["dataset"], "BTCUSD")
                self.assertIn("SIMULATED_SCENARIO", d["data_classification"])
            if fmt == "pdf":
                self.assertIn(se.MODEL_VERSION.encode(), content)


class ScenarioApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_status_simulate_and_agent_routes(self):
        status = self.client.get("/api/research/scenarios/status")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["registered_worker_templates"], 550)
        payload = {
            "instrument": "BTCUSD", "returns": _returns(n=80).tolist(),
            "n_simulations": 1000, "horizons": [10], "seed": 42,
            "sensitivity": False, "audit": False,
        }
        res = self.client.post("/api/research/scenarios/simulate", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertIn("tp_probability", res.json()["horizon_results"][0])
        agent = self.client.post("/api/research/scenarios/agent/worker_001", json=payload)
        self.assertEqual(agent.status_code, 200)
        self.assertEqual(agent.json()["worker_id"], "worker_001")
        self.assertIsNotNone(agent.json()["simulation_id"])

    def test_missing_returns_and_unknown_agent_rejected(self):
        payload = {"instrument": "BTCUSD", "n_simulations": 1000, "sensitivity": False, "audit": False}
        self.assertEqual(self.client.post("/api/research/scenarios/simulate", json=payload).status_code, 400)
        self.assertEqual(self.client.post("/api/research/scenarios/agent/unknown", json=payload).status_code, 400)

    def test_simulate_request_bounds_and_dataset_errors(self):
        base = {"instrument": "BTCUSD", "returns": _returns(n=80).tolist(),
                "n_simulations": 1000, "horizons": [10], "seed": 42, "sensitivity": False, "audit": False}
        for patch_fields in (
            {"student_t_df": 1.0}, {"regime_window": 1}, {"tp_pct": 0}, {"entry_price": 0},
            {"cost_bps": 999}, {"seed": -1}, {"horizons": [0]}, {"volatility_multiplier": 99},
            {"block_size": 0}, {"returns": [0.01] * 10_001},
        ):
            payload = {**base, **patch_fields}
            res = self.client.post("/api/research/scenarios/simulate", json=payload)
            self.assertEqual(res.status_code, 422, msg=str(patch_fields))
        bad_dataset = {**base, "dataset": {"symbol": "AAPL", "limit": "abc"}}
        res = self.client.post("/api/research/scenarios/simulate", json=bad_dataset)
        self.assertEqual(res.status_code, 400)
        self.assertIn("limit", res.json()["detail"])
        missing_dataset = {**base, "dataset": {"symbol": "AAPL", "interval": "1d", "limit": 30}}
        with patch.object(quant_data, "get_bars", return_value={"bars": []}):
            res = self.client.post("/api/research/scenarios/simulate", json=missing_dataset)
        self.assertEqual(res.status_code, 503)
        # Engine-level guard protects direct/orchestration callers too.
        with self.assertRaises(ScenarioValidationError):
            se.simulate_paths(
                np.asarray(_returns(n=40)), model="fat_tailed", n_simulations=1000,
                horizons=[5], seed=1, student_t_df=1.0,
            )

    def test_dataset_endpoint_auto_splits_out_of_sample(self):
        from datetime import timedelta
        base = datetime(2026, 10, 1, tzinfo=timezone.utc)
        bars = []
        for i in range(80):
            price = 100.0 + 0.3 * i
            ts = base + timedelta(days=i)
            bars.append({
                "timestamp": ts.isoformat().replace("+00:00", "Z"),
                "retrieved_at": (ts + timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
                "open": price - 0.1, "high": price + 0.2, "low": price - 0.2,
                "close": price, "volume": 100, "status": "HISTORICAL",
                "source": "yahoo-us-equities", "currency": "USD", "unit": "USD per share",
            })
        payload = {
            "instrument": "AAPL", "dataset": {"symbol": "AAPL", "interval": "1d", "market_group": "us"},
            "n_simulations": 1000, "horizons": [5], "seed": 77, "sensitivity": False, "audit": False,
        }
        with patch("app.quant_research.data.get_bars", return_value={"bars": bars}):
            res = self.client.post("/api/research/scenarios/simulate", json=payload)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["simulation"]["lookahead_guard"]["holdout_excluded_from_simulation"])
        self.assertIsNotNone(body["out_of_sample_validation"]["calibration"])
        self.assertEqual(body["provenance"]["source"], "yahoo-us-equities")

    def test_auth_required_fails_closed_without_leaking_token(self):
        token = "m" * 48
        payload = {"instrument": "BTCUSD", "returns": _returns(n=40).tolist(),
                   "n_simulations": 1000, "horizons": [5], "sensitivity": False, "audit": False}
        with patch.dict(os.environ, {"API_AUTH_REQUIRED": "true", "API_AUTH_TOKEN": token}):
            denied = self.client.post("/api/research/scenarios/simulate", json=payload)
            self.assertIn(denied.status_code, (401, 403))
            self.assertNotIn(token, denied.text)
            # Shared deployment bearer is deliberately downgraded to viewer
            # for sensitive-route policy checks; analyst role is required.
            bearer = self.client.post(
                "/api/research/scenarios/simulate", json=payload,
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(bearer.status_code, 403)
            self.assertNotIn(token, bearer.text)


if __name__ == "__main__":
    unittest.main()
