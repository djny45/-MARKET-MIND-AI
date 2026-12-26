"""Unittests for the delta-hedging research module (stdlib unittest)."""
from __future__ import annotations

import math
import unittest

from app import delta_hedging as dh


class BlackScholesTests(unittest.TestCase):
    def test_nonfinite_extreme_and_bool_inputs_rejected(self):
        for kwargs in (
            dict(spot=float("nan"), strike=100, years=0.25, rate=0.05, volatility=0.25),
            dict(spot=True, strike=100, years=0.25, rate=0.05, volatility=0.25),
            dict(spot=100, strike=100, years=0.25, rate=float("inf"), volatility=0.25),
            dict(spot=1e308, strike=1e308, years=0.25, rate=0.05, volatility=0.25),
            dict(spot=100, strike=100, years=101, rate=0.05, volatility=0.25),
            dict(spot=100, strike=100, years=0.25, rate=3.0, volatility=0.25),
        ):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                dh.bs_greeks(**kwargs)
        base = dict(spot=100, strike=100, years=0.25, rate=0.05, implied_vol=0.25,
                    realised_vol=0.3, position=1)
        with self.assertRaises(ValueError):
            dh.discrete_hedging_simulation(**base, is_call=True, paths=0)
        with self.assertRaises(ValueError):
            dh.discrete_hedging_simulation(**base, is_call=True, paths=5000)
        with self.assertRaises(ValueError):
            dh.hedged_pnl_distribution(**base, is_call=True, seed=-1)
        with self.assertRaises(ValueError):
            dh.verify_simulation_identity(**base, is_call=True, fee_bps=float("inf"))
        with self.assertRaises(ValueError):
            dh.gamma_theta_pnl(**base, contract_count=0)

    def test_delta_hedging_route_query_bounds(self):
        from fastapi.testclient import TestClient
        from app.main import app
        client = TestClient(app)
        ok = client.get("/api/quant/delta-hedging?concept=gamma_theta&paths=10")
        self.assertEqual(ok.status_code, 200)
        for url in (
            "/api/quant/delta-hedging?paths=100000",
            "/api/quant/delta-hedging?paths=0",
            "/api/quant/delta-hedging?spot=nan",
            "/api/quant/delta-hedging?spot=-5",
            "/api/quant/delta-hedging?rate=99",
            "/api/quant/delta-hedging?seed=-1",
            "/api/quant/delta-hedging?fee_bps=-1",
        ):
            res = client.get(url)
            self.assertEqual(res.status_code, 422, msg=url)

    def test_put_call_delta_parity(self):
        call = dh.bs_greeks(100, 100, 0.25, 0.05, 0.25, is_call=True)
        put = dh.bs_greeks(100, 100, 0.25, 0.05, 0.25, is_call=False)
        # Put-call parity: C - P = S - K*exp(-rT); delta difference = 1 (q=0).
        self.assertAlmostEqual(call.delta - put.delta, 1.0, places=12)
        self.assertAlmostEqual(
            call.price - put.price,
            100.0 - 100.0 * math.exp(-0.05 * 0.25),
            places=8,
        )

    def test_gamma_positive_and_theta_signs(self):
        call = dh.bs_greeks(100, 100, 0.25, 0.05, 0.25, is_call=True)
        self.assertGreater(call.gamma, 0)
        self.assertLess(call.theta, 0)  # long option decays
        short_gamma = -call.gamma
        self.assertLess(short_gamma, 0)
        self.assertGreater(-call.theta, 0)

    def test_invalid_market_inputs_rejected(self):
        with self.assertRaises(ValueError):
            dh.bs_greeks(0, 100, 0.25, 0.05, 0.25)
        with self.assertRaises(ValueError):
            dh.bs_greeks(100, 100, 0.25, 0.05, 0)


class GammaThetaTests(unittest.TestCase):
    def test_long_short_flip(self):
        common = dict(
            spot=100.0,
            strike=100.0,
            years=0.25,
            rate=0.05,
            implied_vol=0.25,
            realised_vol=0.40,
        )
        long = dh.gamma_theta_pnl(position=1, **common)
        short = dh.gamma_theta_pnl(position=-1, **common)
        self.assertAlmostEqual(long["cumulative_pnl"], -short["cumulative_pnl"], places=12)
        self.assertLess(long["intervals"][0]["theta_decay"], 0)  # long option decays

    def test_realised_above_implied_positive_gamma_pnl(self):
        result = dh.gamma_theta_pnl(
            spot=100.0,
            strike=100.0,
            years=0.25,
            rate=0.05,
            implied_vol=0.20,
            realised_vol=0.50,
            position=1,
        )
        self.assertGreater(result["intervals"][0]["gamma_pnl"], 0)
        self.assertGreater(result["cumulative_pnl"], 0)


class BreakevenTests(unittest.TestCase):
    def test_higher_costs_raise_breakeven_for_long_gamma(self):
        common = dict(
            spot=100.0,
            strike=100.0,
            years=0.25,
            rate=0.05,
            implied_vol=0.25,
            position=1,
        )
        cheap = dh.breakeven_volatility(fee_bps=2, slippage_bps=1, **common)
        expensive = dh.breakeven_volatility(fee_bps=100, slippage_bps=50, **common)
        self.assertGreater(
            expensive["intervals"][0]["sigma_be"],
            cheap["intervals"][0]["sigma_be"],
        )

    def test_short_gamma_threshold_structure(self):
        result = dh.breakeven_volatility(
            spot=100.0,
            strike=100.0,
            years=0.25,
            rate=0.05,
            implied_vol=0.30,
            position=-1,
        )
        self.assertEqual(len(result["intervals"]), 4)
        self.assertTrue(all(row["sigma_be"] >= 0 for row in result["intervals"]))


class DollarGammaTests(unittest.TestCase):
    def setUp(self):
        self.spot = 100.0
        self.chain = [
            {"strike": 90, "years_to_expiry": 0.25, "is_call": True, "implied_vol": 0.25},
            {"strike": 100, "years_to_expiry": 0.25, "is_call": True, "implied_vol": 0.25},
            {"strike": 110, "years_to_expiry": 0.25, "is_call": False, "implied_vol": 0.25},
        ]

    def test_dollar_gamma_equals_gamma_times_spot_squared(self):
        result = dh.dollar_gamma(spot=self.spot, rate=0.05, chain=self.chain)
        for leg, row in zip(self.chain, result["legs"]):
            greeks = dh.bs_greeks(self.spot, leg["strike"], leg["years_to_expiry"], 0.05, leg["implied_vol"], is_call=leg["is_call"])
            self.assertAlmostEqual(row["dollar_gamma"], greeks.gamma * self.spot ** 2, places=10)

    def test_aggregates_and_atm_concentration(self):
        result = dh.dollar_gamma(spot=self.spot, rate=0.05, chain=self.chain)
        aggregate = result["aggregate"]
        self.assertAlmostEqual(
            aggregate["net_dollar_gamma"],
            sum(row["dollar_gamma"] for row in result["legs"]),
            places=10,
        )
        self.assertTrue(0 < aggregate["atm_concentration_share"] <= 1)
        self.assertEqual(aggregate["atm_strike"], 100)

    def test_missing_chain_rejected(self):
        with self.assertRaises(ValueError):
            dh.dollar_gamma(spot=100.0, rate=0.05, chain=[])


class DiscreteHedgingTests(unittest.TestCase):
    def test_more_frequent_hedging_reduces_error_without_costs(self):
        common = dict(
            spot=100.0,
            strike=100.0,
            years=0.25,
            rate=0.05,
            implied_vol=0.30,
            realised_vol=0.32,
            position=1,
            is_call=True,
            fee_bps=0,
            slippage_bps=0,
            paths=120,
            seed=5,
        )
        result = dh.discrete_hedging_simulation(**common)
        by_freq = {row["frequency"]: row["std_pnl"] for row in result["results"]}
        self.assertLess(by_freq["15min"], by_freq["daily"] * 1.05)

    def test_event_driven_present(self):
        result = dh.discrete_hedging_simulation(
            spot=100.0,
            strike=100.0,
            years=0.25,
            rate=0.05,
            implied_vol=0.30,
            realised_vol=0.32,
            position=1,
            is_call=True,
            paths=40,
            seed=3,
        )
        frequencies = {row["frequency"] for row in result["results"]}
        self.assertEqual(frequencies, {"daily", "hourly", "30min", "15min", "event_driven"})


class DistributionTests(unittest.TestCase):
    def test_reproducible_with_seed(self):
        common = dict(
            spot=100.0,
            strike=100.0,
            years=0.25,
            rate=0.05,
            implied_vol=0.25,
            realised_vol=0.30,
            position=1,
            is_call=True,
            paths=80,
            frequency="daily",
        )
        first = dh.hedged_pnl_distribution(seed=11, **common)
        second = dh.hedged_pnl_distribution(seed=11, **common)
        self.assertEqual(first["simulation"]["mean_pnl"], second["simulation"]["mean_pnl"])
        self.assertEqual(first["simulation"]["median_pnl"], second["simulation"]["median_pnl"])

    def test_var_es_ordering_and_theory_separation(self):
        result = dh.hedged_pnl_distribution(
            spot=100.0,
            strike=100.0,
            years=0.25,
            rate=0.05,
            implied_vol=0.25,
            realised_vol=0.30,
            position=1,
            is_call=True,
            paths=150,
            seed=4,
            frequency="daily",
        )
        sim = result["simulation"]
        self.assertLess(sim["expected_shortfall_95"], sim["var_95"])
        self.assertLess(sim["var_95"], sim["mean_pnl"] + sim["std_pnl"] * 3)
        self.assertIn("gamma_theta_approx", result["theoretical_expectation"])

    def test_long_short_mean_flip(self):
        common = dict(
            spot=100.0,
            strike=100.0,
            years=0.25,
            rate=0.05,
            implied_vol=0.25,
            realised_vol=0.30,
            is_call=True,
            fee_bps=0,
            slippage_bps=0,
            paths=60,
            seed=9,
            frequency="daily",
        )
        long = dh.hedged_pnl_distribution(position=1, **common)
        short = dh.hedged_pnl_distribution(position=-1, **common)
        self.assertAlmostEqual(long["simulation"]["mean_pnl"], -short["simulation"]["mean_pnl"], places=8)


class VerificationTests(unittest.TestCase):
    def test_identity_metrics_present_and_finite(self):
        result = dh.verify_simulation_identity(
            spot=100.0,
            strike=100.0,
            years=0.25,
            rate=0.05,
            implied_vol=0.25,
            realised_vol=0.30,
            position=1,
            is_call=True,
            paths=60,
            seed=2,
            frequency="daily",
        )
        summary = result["summary"]
        for key in (
            "mean_residual",
            "std_residual",
            "max_abs_residual",
            "correlation",
            "regression_slope_sim_on_theory",
        ):
            self.assertTrue(math.isfinite(summary[key]), key)
        self.assertGreaterEqual(summary["correlation"], -1.0)
        self.assertLessEqual(summary["correlation"], 1.0)
        self.assertGreaterEqual(summary["max_abs_residual"], 0.0)

    def test_near_expiry_runs(self):
        result = dh.verify_simulation_identity(
            spot=100.0,
            strike=100.0,
            years=0.05,
            rate=0.05,
            implied_vol=0.40,
            realised_vol=0.45,
            position=1,
            is_call=True,
            paths=30,
            seed=8,
            frequency="daily",
        )
        self.assertTrue(math.isfinite(result["summary"]["max_abs_residual"]))


if __name__ == "__main__":
    unittest.main()