"""Fixture-based tests for Tredye-inspired market structure pipeline (Issue #114)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import unittest

from app.data_licensing_gate import DataLicensingGate
from app.market_structure_pipeline import (
    CrossVenueObservation,
    GOLD_INSTRUMENT_CLASSES,
    compare_cross_venue_observations,
    run_market_structure_pipeline,
)


class _AuthorizedGate(DataLicensingGate):
    def validate(self, provider_name: str) -> dict:
        return {"authorized": True, "status": "authorized", "reason": "licensed"}


class MarketStructurePipelineTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 29, 12, 0, 10, tzinfo=timezone.utc)
        self.t1 = (self.now - timedelta(seconds=10)).isoformat().replace("+00:00", "Z")
        self.t2 = (self.now - timedelta(seconds=5)).isoformat().replace("+00:00", "Z")
        self.rx = self.now.isoformat().replace("+00:00", "Z")

    def _trade(self, eid: str, side: str, qty: float, ts: str, seq: int, status: str = "historical"):
        return {
            "event_id": eid,
            "event_type": "trade",
            "instrument_id": "binance:spot:BTCUSDT",
            "provider": "binance-public-spot",
            "venue": "Binance Spot",
            "event_time": ts,
            "received_at": self.rx,
            "sequence_number": seq,
            "status": status,
            "currency": "USDT",
            "payload": {"price": 95000.0, "quantity": qty, "side": side},
        }

    def test_complete_trade_classification_computes_deterministic_cvd(self):
        result = run_market_structure_pipeline(
            [self._trade("t1", "buy", 2.5, self.t1, 1), self._trade("t2", "sell", 1.0, self.t2, 2)],
            now=self.now,
        )
        self.assertEqual(result["orderflow"]["status"], "COMPUTED")
        self.assertEqual(result["orderflow"]["cvd"], 1.5)
        self.assertEqual(result["status"], "HISTORICAL")
        self.assertFalse(result["broker_execution"])

    def test_unknown_trade_side_remains_unknown_and_withholds_cvd(self):
        result = run_market_structure_pipeline(
            [self._trade("t1", "buy", 2.0, self.t1, 1), self._trade("t2", "unknown", 1.0, self.t2, 2)],
            now=self.now,
        )
        self.assertEqual(result["orderflow"]["status"], "UNAVAILABLE")
        self.assertIsNone(result["orderflow"]["cvd"])
        self.assertEqual(result["orderflow"]["unknown_side_trades"], 1)
        self.assertIn("withheld", result["orderflow"]["reason"].lower())

    def test_live_status_requires_licensing_attestation_and_runtime_health(self):
        events = [self._trade("t1", "buy", 1.0, self.t1, 1)]
        unhealthy = run_market_structure_pipeline(
            events, now=self.now, attested_sources=("binance-public-spot",), provider_healthy=False, licensing_gate=_AuthorizedGate(),
        )
        self.assertEqual(unhealthy["status"], "HISTORICAL")

        live = run_market_structure_pipeline(
            events, now=self.now, attested_sources=("binance-public-spot",), provider_healthy=True, licensing_gate=_AuthorizedGate(),
        )
        self.assertEqual(live["status"], "LIVE")

        synthetic = run_market_structure_pipeline(
            [self._trade("t1", "buy", 1.0, self.t1, 1, status="synthetic")],
            now=self.now, attested_sources=("binance-public-spot",), provider_healthy=True, licensing_gate=_AuthorizedGate(),
        )
        self.assertEqual(synthetic["status"], "SYNTHETIC")

    def test_rejects_naive_timestamps_duplicates_and_out_of_order_events(self):
        naive = self._trade("t1", "buy", 1.0, "2026-12-29T12:00:00", 1)
        with self.assertRaises(Exception):
            run_market_structure_pipeline([naive], now=self.now)

        dup = [self._trade("t1", "buy", 1.0, self.t1, 1), self._trade("t1", "sell", 1.0, self.t2, 2)]
        with self.assertRaises(ValueError):
            run_market_structure_pipeline(dup, now=self.now)

        ooo = [self._trade("t1", "buy", 1.0, self.t2, 2), self._trade("t2", "sell", 1.0, self.t1, 1)]
        with self.assertRaises(ValueError):
            run_market_structure_pipeline(ooo, now=self.now)

    def test_order_book_liquidation_funding_and_open_interest_aggregation(self):
        events = [
            {
                "event_id": "ob1", "event_type": "order_book_snapshot",
                "instrument_id": "binance:usdm_perp:BTCUSDT", "provider": "binance-public-usdm-futures",
                "venue": "Binance USD-M Futures", "event_time": self.t1, "received_at": self.rx,
                "sequence_number": 10, "status": "historical",
                "payload": {"bids": [{"price": 95000.0, "quantity": 2.0}], "asks": [{"price": 95005.0, "quantity": 1.0}]},
            },
            {
                "event_id": "liq1", "event_type": "liquidation",
                "instrument_id": "binance:usdm_perp:BTCUSDT", "provider": "binance-public-usdm-futures",
                "venue": "Binance USD-M Futures", "event_time": self.t2, "received_at": self.rx,
                "sequence_number": 11, "status": "historical",
                "payload": {"price": 95000.0, "quantity": 0.5, "side": "sell"},
            },
            {
                "event_id": "f1", "event_type": "funding",
                "instrument_id": "binance:usdm_perp:BTCUSDT", "provider": "binance-public-usdm-futures",
                "venue": "Binance USD-M Futures", "event_time": self.t2, "received_at": self.rx,
                "sequence_number": 12, "status": "historical",
                "payload": {"rate": 0.0001, "interval": "8h", "settlement_currency": "USDT"},
            },
            {
                "event_id": "oi1", "event_type": "open_interest",
                "instrument_id": "binance:usdm_perp:BTCUSDT", "provider": "binance-public-usdm-futures",
                "venue": "Binance USD-M Futures", "event_time": self.t2, "received_at": self.rx,
                "sequence_number": 13, "status": "historical",
                "payload": {"value": 51000.0, "unit": "BTC"},
            },
        ]
        result = run_market_structure_pipeline(events, now=self.now)
        self.assertEqual(result["order_book"]["status"], "reconstructed_from_supplied_events")
        self.assertEqual(result["liquidations"]["count"], 1)
        self.assertEqual(result["liquidations"]["sell_notional"], 47500.0)
        self.assertEqual(result["funding"]["rate"], 0.0001)
        self.assertEqual(result["open_interest"]["open_interest"], 51000.0)

    def test_cross_venue_compatibility_rejects_incompatible_gold_and_contract_types(self):
        self.assertIn("PAXG_USDT", GOLD_INSTRUMENT_CLASSES)
        spot_gold = CrossVenueObservation("p1", "SpotVenue", "XAUUSD_SPOT", "XAU", "USD", "troy_ounce", "spot", 2650.0, self.now, self.now)
        comex_gold = CrossVenueObservation("p2", "COMEX", "COMEX_GC_FUT", "XAU", "USD", "troy_ounce", "futures", 2665.0, self.now, self.now)
        paxg = CrossVenueObservation("p3", "CoinGecko", "PAXG_USDT", "PAXG", "USDT", "token_oz", "tokenized", 2655.0, self.now, self.now)
        spot_gold_2 = CrossVenueObservation("p4", "SpotVenueB", "XAUUSD_SPOT", "XAU", "USD", "troy_ounce", "spot", 2651.0, self.now, self.now)

        incomp_fut = compare_cross_venue_observations(spot_gold, comex_gold)
        self.assertFalse(incomp_fut["compatible"])
        self.assertEqual(incomp_fut["status"], "UNAVAILABLE")
        self.assertTrue(any("Contract type mismatch" in r for r in incomp_fut["reasons"]))

        incomp_paxg = compare_cross_venue_observations(spot_gold, paxg)
        self.assertFalse(incomp_paxg["compatible"])
        self.assertEqual(incomp_paxg["status"], "UNAVAILABLE")

        compat = compare_cross_venue_observations(spot_gold, spot_gold_2)
        self.assertTrue(compat["compatible"])
        self.assertEqual(compat["spread"], -1.0)


if __name__ == "__main__":
    unittest.main()
