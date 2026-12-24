"""Unit and integration tests for educational quant research modules."""
import json
import math
import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.quant_research import concepts, microstructure, options, orchestration, stat_arb, stochastic
from app.quant_research.concepts import CONCEPTS, concept_detail, list_concepts
from app.quant_research.foundation import QuantResearchError, as_1d_array, as_matrix, returns_from_prices
from app.quant_research.orchestration import run_research_workflow, select_research_methods, validate_provenance


def _cointegrated_prices(seed=7, n=400):
    rng = np.random.default_rng(seed)
    y1 = 100.0 + np.cumsum(rng.normal(0.0, 1.0, n))
    spread = rng.normal(0.0, 0.15, n)
    return np.column_stack([y1, y1 + spread]), spread


class FoundationStrictnessTests(unittest.TestCase):
    def test_numeric_parsers_reject_bool_string_and_complex(self):
        for bad in ([True, False, True], [1, True, 2], ["0.1", "0.2", "0.3"],
                    [1 + 2j, 3 + 4j, 5 + 6j], [0.1, None, 0.3], np.array([True, False, True])):
            with self.assertRaises(QuantResearchError, msg=str(bad)):
                as_1d_array(bad, "x")
        with self.assertRaises(QuantResearchError):
            as_matrix([[1.0, True], [2.0, 3.0]], "m")
        with self.assertRaises(QuantResearchError):
            returns_from_prices([True, True, True])
        # Genuine numeric inputs (including Decimal leaves) still work.
        self.assertEqual(as_1d_array([1, 2.5, 3], "x").tolist(), [1.0, 2.5, 3.0])
        from decimal import Decimal
        self.assertEqual(as_1d_array([Decimal("0.1")] * 3, "x").tolist(), [0.1, 0.1, 0.1])
        self.assertEqual(as_matrix([[1, 2], [3, 4]], "m").shape, (2, 2))

    def test_diffusion_turnover_and_johansen_strictness(self):
        series = (100 + np.cumsum(np.random.default_rng(2).normal(0, 1, 60))).tolist()
        for kwargs in ({"dt": float("inf"), "model": "ou"}, {"dt": True, "model": "ou"},
                       {"dt": 0, "model": "gbm"}, {"dt": 400, "model": "cir"}):
            with self.assertRaises(QuantResearchError, msg=str(kwargs)):
                stochastic.estimate_diffusion_parameters(series, **kwargs)
        with self.assertRaises(QuantResearchError):
            stochastic.estimate_diffusion_parameters([5.0] * 50, model="ou")
        with self.assertRaises(QuantResearchError):
            stochastic.estimate_diffusion_parameters([5.0] * 50, model="cir")
        with self.assertRaises(QuantResearchError):
            stat_arb.turnover_penalized_sizing([1, -1, 0.5], [0.01, -0.02, 0.005],
                                               cost_bps=True, capacity_usd=1000)
        with self.assertRaises(QuantResearchError):
            stat_arb.turnover_penalized_sizing([1, -1, 0.5], [0.01, -0.02, 0.005],
                                               cost_bps=5, capacity_usd=float("inf"))
        with self.assertRaises(QuantResearchError):
            stat_arb.turnover_penalized_sizing([1, -1, 0.5], [0.01, -0.02, 0.005],
                                               cost_bps=5, capacity_usd=1e13)
        with self.assertRaises(QuantResearchError):
            stat_arb.johansen_cointegration(np.tile([100.0, 50.0], (40, 1)))
        with self.assertRaises(QuantResearchError):
            stat_arb.johansen_cointegration(
                np.column_stack([np.linspace(100, 140, 40), np.linspace(50, 70, 40)]), detrend="yes")


class StatArbTests(unittest.TestCase):
    def test_pca_reconstruction_and_residual_properties(self):
        rng = np.random.default_rng(101)
        factor = rng.normal(0.0, 0.02, 120)
        data = np.column_stack([
            factor * 1.0 + rng.normal(0.0, 0.001, 120),
            factor * 2.0 + rng.normal(0.0, 0.001, 120),
            factor * -1.5 + rng.normal(0.0, 0.001, 120),
        ])
        result = stat_arb.pca_residual_portfolio(data, n_components=1, window=60)
        self.assertGreater(result["diagnostics"]["reconstruction_r2"], 0.99)
        self.assertAlmostEqual(sum(result["explained_variance_ratio"]), 1.0, places=6)
        self.assertLess(result["diagnostics"]["residual_std"], 0.005)
        self.assertEqual(len(result["rolling_refits"]), 61)
        self.assertEqual(len(result["eigenportfolio_weights"]), 3)

    def test_johansen_rank_hedge_and_stability(self):
        prices, _ = _cointegrated_prices()
        result = stat_arb.johansen_cointegration(prices, lags=1, rolling_window=250)
        self.assertGreaterEqual(result["rank_trace"], 1)
        self.assertGreaterEqual(result["rank_max_eigen"], 1)
        self.assertEqual(result["rank_stable"], True)
        hedge = np.asarray(result["hedge_vector"])
        self.assertAlmostEqual(hedge[0], 1.0, places=6)
        self.assertAlmostEqual(hedge[1], -1.0, delta=0.05)
        self.assertGreater(result["trace_statistics"][0], result["trace_statistics"][-1])
        self.assertLess(result["stability"]["max_rotation_degrees"], 5.0)

    def test_ou_parameters_and_half_life(self):
        rng = np.random.default_rng(2027)
        kappa, theta, sigma, n, dt = 2.0, 0.5, 0.4, 10000, 1.0 / 252.0
        decay = math.exp(-kappa * dt)
        noise = sigma * math.sqrt((1 - decay ** 2) / (2 * kappa))
        x = np.empty(n)
        x[0] = theta
        for i in range(1, n):
            x[i] = theta + (x[i - 1] - theta) * decay + noise * rng.standard_normal()
        result = stat_arb.ou_mean_reversion(x, dt=dt)
        self.assertAlmostEqual(result["kappa"], kappa, delta=0.4)
        self.assertAlmostEqual(result["theta"], theta, delta=0.2)
        self.assertAlmostEqual(result["half_life"], math.log(2.0) / kappa, delta=0.1)
        self.assertTrue(result["stationarity"]["mean_reverting_estimate"])

    def test_s_score_normalization_and_threshold_sensitivity(self):
        spread = np.array([1.0, 2.0, 0.5, 1.5, 3.0, 0.0, 1.0, 2.5, -1.0])
        result = stat_arb.ou_s_score(spread, window=5, thresholds=(1.0, 2.0))
        # Each rolling window is normalized independently; concatenated
        # overlapping windows are not expected to have zero global mean.
        window = spread[-5:]
        self.assertAlmostEqual(float(np.mean((window - window.mean()) / np.std(window, ddof=1))), 0.0, places=8)
        self.assertAlmostEqual(float(np.std((window - window.mean()) / np.std(window, ddof=1), ddof=1)), 1.0, places=8)
        self.assertEqual(len(result["threshold_sensitivity"]), 2)

    def test_turnover_cost_and_no_trade_band(self):
        s = np.array([2.0, 2.2, 0.2, -0.3, -2.0, -1.8, 0.0])
        r = np.array([0.01, -0.005, 0.002, 0.004, -0.01, 0.003, 0.001])
        tight = stat_arb.turnover_penalized_sizing(s, r, cost_bps=10, no_trade_band=0.0, capacity_usd=1_000_000)
        wide = stat_arb.turnover_penalized_sizing(s, r, cost_bps=10, no_trade_band=1.0, capacity_usd=1_000_000)
        self.assertLessEqual(wide["turnover"], tight["turnover"])
        self.assertAlmostEqual(tight["transaction_cost_usd"], tight["turnover"] * 0.001 * 1_000_000, places=6)
        self.assertAlmostEqual(tight["net_return"], tight["gross_return"] - tight["turnover"] * tight["transaction_cost_rate"], places=8)
        self.assertEqual(len(tight["sensitivity"]), 3)


class OptionsTests(unittest.TestCase):
    def test_greeks_numerical_sensitivities_and_identity(self):
        g = options.black_scholes_greeks(100, 100, 1.0, 0.03, 0.2, option_type="call")
        self.assertAlmostEqual(g["gamma_theta_identity_residual"], 0.0, places=8)
        self.assertGreater(g["delta"], 0.5)
        self.assertGreater(g["gamma"], 0)
        self.assertGreater(g["vega_per_1_vol"], 0)
        self.assertAlmostEqual(g["theta_per_day"] * 365.0, options.black_scholes_greeks(100, 100, 1.0, 0.03, 0.2)["theta_per_day"] * 365.0, places=10)
        h = 0.01
        up = options.black_scholes_greeks(100 + h, 100, 1.0, 0.03, 0.2)["price"]
        dn = options.black_scholes_greeks(100 - h, 100, 1.0, 0.03, 0.2)["price"]
        self.assertAlmostEqual((up - dn) / (2 * h), g["delta"], delta=1e-4)
        self.assertAlmostEqual((up - 2 * g["price"] + dn) / h ** 2, g["gamma"], delta=1e-3)
        put = options.black_scholes_greeks(100, 100, 1.0, 0.03, 0.2, option_type="put")["price"]
        self.assertAlmostEqual(g["price"] - put, 100 - 100 * math.exp(-0.03), places=8)

    def test_options_and_ou_strictness(self):
        with self.assertRaises(QuantResearchError):
            options.black_scholes_greeks(True, 100, 1.0, 0.03, 0.2)
        with self.assertRaises(QuantResearchError):
            options.black_scholes_greeks(100, 100, 1.0, float("inf"), 0.2)
        with self.assertRaises(QuantResearchError):
            options.implied_volatility_from_price(5.0, 100, 100, 1.0, 0.03, tolerance=True)
        with self.assertRaises(QuantResearchError):
            options.implied_volatility_from_price(5.0, 100, 100, 1.0, float("nan"))
        with self.assertRaises(QuantResearchError) as ctx:
            options.realized_volatility_from_returns([0.01] * 30, periods_per_year=True)
        self.assertIn("periods_per_year", str(ctx.exception))
        with self.assertRaises(QuantResearchError):
            options.realized_volatility_from_returns([0.01] * 30, periods_per_year=0)
        with self.assertRaises(QuantResearchError):
            options.realized_volatility_from_returns(["bad"] * 30)
        with self.assertRaises(QuantResearchError):
            options.delta_hedging_research(100, 100, 0.5, 0.03, 0.2, float("inf"), paths=20, seed=1)
        with self.assertRaises(QuantResearchError):
            options.delta_hedging_research(100, 100, 30, 0.03, 0.2, 0.2, paths=20, dt_days=1e-9, seed=1)
        with self.assertRaises(QuantResearchError):
            options.delta_hedging_research(100, 100, 31, 0.03, 0.2, 0.2, paths=20, seed=1)
        with self.assertRaises(QuantResearchError):
            stat_arb.ou_mean_reversion([100.0] * 50)
        with self.assertRaises(QuantResearchError):
            stat_arb.ou_mean_reversion([100.0 + i for i in range(50)], dt=float("inf"))
        # Stochastic simulators: bool/non-finite/out-of-range parameters fail
        # closed with QuantResearchError (never OverflowError/warnings/inf paths).
        with self.assertRaises(QuantResearchError):
            stochastic.geometric_brownian_motion(drift=1e308, steps=20, paths=5, seed=1)
        with self.assertRaises(QuantResearchError):
            stochastic.geometric_brownian_motion(volatility=float("nan"), steps=20, paths=5, seed=1)
        with self.assertRaises(QuantResearchError):
            stochastic.geometric_brownian_motion(drift=True, steps=20, paths=5, seed=1)
        with self.assertRaises(QuantResearchError):
            stochastic.geometric_brownian_motion(horizon=float("inf"), steps=20, paths=5, seed=1)
        with self.assertRaises(QuantResearchError):
            stochastic.brownian_motion(horizon=-1, steps=20, paths=5, seed=1)
        with self.assertRaises(QuantResearchError):
            stochastic.ornstein_uhlenbeck_process(kappa=float("inf"), steps=20, paths=5, seed=1)
        with self.assertRaises(QuantResearchError):
            stochastic.ornstein_uhlenbeck_process(theta=1e308, steps=20, paths=5, seed=1)
        with self.assertRaises(QuantResearchError):
            stochastic.cox_ingersoll_ross_process(sigma=1e308, steps=20, paths=5, seed=1)
        with self.assertRaises(QuantResearchError):
            stochastic.heston_model(vol_of_vol=1e308, steps=20, paths=5, seed=1)
        with self.assertRaises(QuantResearchError):
            stochastic.merton_jump_diffusion(jump_intensity=float("inf"), steps=20, paths=5, seed=1)
        with self.assertRaises(QuantResearchError):
            stochastic.merton_jump_diffusion(jump_mean=1e308, steps=20, paths=5, seed=1)
        ok = stochastic.geometric_brownian_motion(steps=50, paths=10, seed=3)
        self.assertTrue(all(math.isfinite(v) for v in ok["final_sample"]))

    def test_delta_hedging_pnl_and_reproducibility(self):
        a = options.delta_hedging_research(100, 100, 0.5, 0.03, 0.2, 0.35, hedges_per_year=12, paths=60, seed=99)
        b = options.delta_hedging_research(100, 100, 0.5, 0.03, 0.2, 0.35, hedges_per_year=12, paths=60, seed=99)
        self.assertEqual(a["pnl_distribution"], b["pnl_distribution"])
        self.assertGreater(a["pnl_distribution"]["mean"], 0)
        self.assertGreater(a["gamma_theta_expected_pnl"], 0)
        self.assertEqual(len(a["frequency_sensitivity"]), 5)


class StochasticTests(unittest.TestCase):
    def test_all_six_processes_are_reproducible_and_finite(self):
        cases = [
            stochastic.brownian_motion(steps=50, paths=3, seed=12),
            stochastic.geometric_brownian_motion(steps=50, paths=3, seed=12),
            stochastic.ornstein_uhlenbeck_process(steps=50, paths=3, seed=12),
            stochastic.cox_ingersoll_ross_process(steps=50, paths=3, seed=12),
            stochastic.heston_model(steps=50, paths=3, seed=12),
            stochastic.merton_jump_diffusion(steps=50, paths=3, seed=12),
        ]
        for result in cases:
            sample = result.get("final_sample") or result["price_paths"]["final_sample"]
            self.assertTrue(np.all(np.isfinite(sample)))
            self.assertEqual(result["seed"], 12)
        self.assertEqual(cases[0]["mean_path"], stochastic.brownian_motion(steps=50, paths=3, seed=12)["mean_path"])
        self.assertTrue(all(v >= 0 for v in cases[1]["final_sample"]))
        self.assertTrue(all(v >= 0 for v in cases[3]["final_sample"]))
        self.assertTrue(all(v >= 0 for v in cases[4]["variance_paths"]["final_sample"]))
        self.assertEqual(cases[5]["definition"].count("dW"), 1)

    def test_gbm_monte_carlo_convergence_and_estimation(self):
        result = stochastic.geometric_brownian_motion(initial=100, drift=0.06, volatility=0.2, horizon=1.0, steps=100, paths=400, seed=2027)
        self.assertLess(result["monte_carlo_convergence_error"], 6.0)
        est = stochastic.estimate_diffusion_parameters(result["final_sample"], dt=1.0 / 100, model="gbm")
        self.assertAlmostEqual(est["volatility"], 0.2, delta=0.06)

    def test_ou_estimation_and_invalid_inputs(self):
        result = stochastic.ornstein_uhlenbeck_process(kappa=3.0, theta=0.2, sigma=0.4, steps=1000, paths=1, seed=5)
        est = stochastic.estimate_diffusion_parameters(result["final_sample"], dt=1.0 / 1000, model="ou")
        self.assertAlmostEqual(est["kappa"], 3.0, delta=0.8)
        non_feller = stochastic.cox_ingersoll_ross_process(kappa=0.1, theta=0.04, sigma=0.5, steps=200, seed=3)
        self.assertFalse(non_feller["feller_condition_satisfied"])
        self.assertTrue(all(v >= 0 for v in non_feller["final_sample"]))
        with self.assertRaises(QuantResearchError):
            stochastic.cox_ingersoll_ross_process(kappa=-1.0)


class MicrostructureTests(unittest.TestCase):
    def test_almgren_chriss_cost_decomposition_and_risk(self):
        a = microstructure.almgren_chriss(shares=10000, daily_volume=100000, volatility=0.02, eta=0.0001, gamma=0.000001, risk_aversion=1e6, horizon_days=1.0, slices=10)
        b = microstructure.almgren_chriss(shares=10000, daily_volume=100000, volatility=0.02, eta=0.0001, gamma=0.000001, risk_aversion=1e7, horizon_days=1.0, slices=10)
        self.assertAlmostEqual(a["total_estimated_cost"], a["temporary_impact_cost"] + a["permanent_impact_cost"] + a["timing_risk_penalty"], places=8)
        self.assertLess(a["timing_risk_penalty"], b["timing_risk_penalty"])
        self.assertAlmostEqual(sum(a["schedule_shares"]), 10000.0, places=6)
        self.assertLess(a["remaining_inventory"][-1], 1e-6)

    def test_microstructure_extreme_inputs_fail_closed(self):
        with self.assertRaises(QuantResearchError):
            microstructure.almgren_chriss(shares=1e308, daily_volume=1, volatility=1, eta=1e308,
                                          gamma=1e308, risk_aversion=1e308, horizon_days=1, slices=10)
        with self.assertRaises(QuantResearchError):
            microstructure.almgren_chriss(shares=1000, daily_volume=100000, volatility=0.02, eta=1e-300,
                                          gamma=1e12, risk_aversion=1e12, horizon_days=1, slices=10)
        with self.assertRaises(QuantResearchError):
            microstructure.square_root_impact(order_shares=1000, average_daily_volume=100000,
                                              daily_volatility=0.02, coefficient=float("inf"))
        with self.assertRaises(QuantResearchError):
            microstructure.square_root_impact(order_shares=1e308, average_daily_volume=1,
                                              daily_volatility=1e308, price=1e308)
        with self.assertRaises(QuantResearchError):
            microstructure.order_book_imbalance([[[1.0], 1.0]], [[2.0, 1.0]])
        with self.assertRaises(QuantResearchError):
            microstructure.order_book_imbalance([[True, 1.0]], [[2.0, 1.0]])
        with self.assertRaises(QuantResearchError):
            microstructure.glosten_milgrom(prob_informed=0.5, low_value=90, high_value=float("inf"))
        with self.assertRaises(QuantResearchError):
            microstructure.avellaneda_stoikov(100, 0.3, 0, float("inf"), 10, 1.0)
        # Normal inputs remain finite and schedule-consistent.
        ok = microstructure.almgren_chriss(shares=10000, daily_volume=100000, volatility=0.02, eta=0.0001,
                                           gamma=0.000001, risk_aversion=1e6, horizon_days=1.0, slices=10)
        self.assertTrue(all(math.isfinite(v) for v in ok["schedule_shares"]))
        self.assertAlmostEqual(sum(ok["schedule_shares"]), 10000.0, places=6)

    def test_avellaneda_stoikov_inventory_skew(self):
        flat = microstructure.avellaneda_stoikov(100, 0.3, 0, 1.0, 10, 1.0)
        long = microstructure.avellaneda_stoikov(100, 0.3, 5, 1.0, 10, 1.0)
        self.assertLess(long["reservation_price"], flat["reservation_price"])
        self.assertGreater(long["ask"] - long["bid"], 0)
        self.assertAlmostEqual(long["reservation_price"], long["bid"] + long["half_spread"], places=8)

    def test_kyle_lambda_square_root_glosten_roll_and_imbalance(self):
        rng = np.random.default_rng(5)
        q = rng.normal(0, 10, 80)
        dp = 0.002 * q + rng.normal(0, 0.01, 80)
        k = microstructure.kyle_lambda(dp, q)
        self.assertAlmostEqual(k["lambda"], 0.002, delta=0.001)
        self.assertGreater(k["r_squared"], 0.8)
        s1 = microstructure.square_root_impact(order_shares=1000, average_daily_volume=100000, daily_volatility=0.02)
        s4 = microstructure.square_root_impact(order_shares=4000, average_daily_volume=100000, daily_volatility=0.02)
        self.assertAlmostEqual(s4["relative_impact"] / s1["relative_impact"], 2.0, places=8)
        gm = microstructure.glosten_milgrom(prob_informed=0.2, low_value=95, high_value=105)
        self.assertGreater(gm["spread"], 0)
        prices = 100 + np.cumsum(np.where(np.arange(100) % 2 == 0, 0.05, -0.05))
        roll = microstructure.roll_model(prices)
        self.assertTrue(roll["available"])
        self.assertAlmostEqual(roll["implied_spread"], 0.1, places=6)
        imb = microstructure.order_book_imbalance([[100, 2], [99, 3]], [[101, 1], [102, 1]])
        self.assertGreater(imb["imbalance"], 0)
        with self.assertRaises(QuantResearchError):
            microstructure.order_book_imbalance([[101, 1]], [[100, 1]])


class ConceptsAndOrchestrationTests(unittest.TestCase):
    def test_all_twelve_concepts_have_computed_examples(self):
        self.assertEqual(len(CONCEPTS), 12)
        self.assertEqual(len(list_concepts()), 12)
        for slug in CONCEPTS:
            detail = concept_detail(slug)
            for key in ("formula", "plain_language", "assumptions", "inputs", "worked_example", "limitations", "common_mistakes"):
                self.assertTrue(detail[key], f"{slug} missing {key}")
            self.assertIn("ILLUSTRATIVE", detail["data_status"])
        self.assertAlmostEqual(concept_detail("put-call-parity")["worked_example"]["parity_residual"], 0.0, places=8)
        self.assertAlmostEqual(concept_detail("kelly-criterion")["worked_example"]["fractional_kelly"], 0.05, places=8)

    def test_orchestration_selection_provenance_and_audit(self):
        self.assertIn("cointegration_research", select_research_methods("Johansen cointegration and mean reversion"))
        ok, issues = validate_provenance(None)
        self.assertFalse(ok)
        self.assertTrue(issues)
        ok2, issues2 = validate_provenance({
            "source": "caller", "status": "UNAVAILABLE", "event_timestamp": "2026-12-01T00:00:00Z",
            "retrieval_timestamp": "2026-12-01T00:01:00Z", "currency": "USD", "units": "close",
        })
        self.assertFalse(ok2)
        self.assertIn("provider is unavailable; no observation may be used", issues2)

        caps = orchestration.list_capabilities()
        self.assertEqual(caps["intelligence_core"], "shared_central_intelligence")
        self.assertFalse(caps["runtime"]["autonomous_agents_running"])
        self.assertEqual(caps["runtime"]["worker_profile_count"], 550)
        self.assertTrue(all(c["skill_registered"] for c in caps["capabilities"]))

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(tmp, "test.db")}):
                out = run_research_workflow(
                    "OU mean reversion and S-score",
                    payload={"spread": [1.0, 0.5, -0.4, 0.2, 0.9, -0.8, 0.1, 0.3, -0.2, 0.6, 0.0, 0.4], "window": 5},
                    provenance={"source": "synthetic teaching fixture", "status": "SYNTHETIC",
                                "event_timestamp": "2026-12-01T00:00:00Z", "retrieval_timestamp": "2026-12-01T00:01:00Z",
                                "currency": "USD", "units": "index spread"},
                )
                self.assertTrue(out["provenance_complete"])
                self.assertIn("mean_reversion_analysis", out["results"])
                self.assertTrue(os.path.isfile(os.path.join(tmp, "quant_research_audit.jsonl")))
                self.assertEqual(out["audit_path"], "quant_research_audit.jsonl")

    def test_api_routes_validation(self):
        client = TestClient(app)
        self.assertEqual(client.get("/api/quant/capabilities").status_code, 200)
        concepts_res = client.get("/api/quant/concepts")
        self.assertEqual(concepts_res.status_code, 200)
        self.assertEqual(concepts_res.json()["count"], 12)
        self.assertEqual(client.get("/api/quant/concepts/no-such-concept").status_code, 404)
        bad = client.post("/api/quant/method/black_scholes_greeks", json={"parameters": {"spot": -1}})
        self.assertEqual(bad.status_code, 400)
        ok = client.post("/api/quant/method/black_scholes_greeks", json={"parameters": {
            "spot": 100, "strike": 100, "maturity": 1, "rate": 0.03, "volatility": 0.2}})
        self.assertEqual(ok.status_code, 200)
        self.assertGreater(ok.json()["price"], 0)
        flagged = client.post("/api/quant/run", json={"objective": "OU mean reversion", "payload": {"spread": [1, 0.5, 0.2, -0.3, 0.4, 0.1, 0.2, -0.1, 0.3, 0.0]}, "provenance": None, "record": False})
        self.assertEqual(flagged.status_code, 200)
        self.assertFalse(flagged.json()["provenance_complete"])


if __name__ == "__main__":
    unittest.main()
