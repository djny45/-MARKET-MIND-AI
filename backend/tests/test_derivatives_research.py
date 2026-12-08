"""Funding, open-interest and liquidation research contract tests."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.liquidity_research import build_derivatives_snapshot
from app.main import app


def funding_payload(symbol="BTC-USDT-SWAP"):
    return {
        "source": "okx-public",
        "symbol": symbol,
        "funding_rate": 0.0001,
        "funding_time": "2026-12-08T00:00:00+00:00",
        "open_interest_usd": 1_929_248_672.77,
        "open_interest_time": "2026-12-08T00:01:00+00:00",
        "retrieved_at": "2026-12-08T00:02:00+00:00",
        "status": "historical",
        "status_label": "HISTORICAL",
        "observation_type": "provider_reported",
    }


def history_payload(symbol="BTC-USDT-SWAP"):
    return {
        "source": "okx-public",
        "symbol": symbol,
        "observations": [
            {"symbol": symbol, "funding_rate": 0.0001,
             "funding_time": "2026-12-08T00:00:00+00:00"},
            {"symbol": symbol, "funding_rate": 0.00008,
             "funding_time": "2026-12-07T16:00:00+00:00"},
        ],
        "count": 2,
        "status": "historical",
        "status_label": "HISTORICAL",
        "retrieved_at": "2026-12-08T00:02:00+00:00",
    }


def liquidation_payload(family="BTC-USDT"):
    return {
        "source": "okx-public",
        "inst_family": family,
        "events": [
            {"symbol": "BTC-USDT-SWAP", "side": "long", "price": 100.0,
             "size": 2.0, "notional": 200.0,
             "event_time": "2026-12-08T00:00:00+00:00"},
            {"symbol": "BTC-USDT-SWAP", "side": "short", "price": 101.0,
             "size": 1.0, "notional": 101.0,
             "event_time": "2026-12-08T00:00:01+00:00"},
        ],
        "count": 2,
        "status": "historical",
        "status_label": "HISTORICAL",
        "retrieved_at": "2026-12-08T00:02:00+00:00",
        "observation_type": "provider_reported",
    }


def hyperliquid_payload(symbol="BTC"):
    return {
        "source": "hyperliquid-public",
        "symbol": symbol,
        "funding_rate": 0.0000125,
        "open_interest_base": 50462.30246,
        "open_interest_usd": 2329000000.0,
        "mark_price": 46153.0,
        "event_time": None,
        "retrieved_at": "2026-12-08T00:02:00+00:00",
        "status": "historical",
        "status_label": "HISTORICAL",
    }


class DerivativesSnapshotTests(unittest.TestCase):
    def test_combines_observed_and_derived_values_with_provenance(self):
        row = build_derivatives_snapshot(
            symbol="BTC-USDT-SWAP",
            funding_payload=funding_payload(),
            funding_history_payload=history_payload(),
            liquidation_payload=liquidation_payload(),
            hyperliquid_payload=hyperliquid_payload(),
        )
        self.assertEqual(row["status"], "historical")
        self.assertEqual(row["funding"]["funding_rate"], 0.0001)
        self.assertEqual(row["funding"]["open_interest_usd"], 1_929_248_672.77)
        self.assertEqual(row["funding_history"]["count"], 2)
        self.assertEqual(row["liquidations"]["count"], 2)
        self.assertEqual(row["liquidations"]["derived_summary"]["total_notional"], 301.0)
        self.assertEqual(
            row["liquidations"]["derived_summary"]["by_side"]["long"]["count"], 1
        )
        self.assertIn("hyperliquid.open_interest_usd", row["data_classes"]["derived"])
        self.assertEqual(row["predictions"], [])
        self.assertEqual(row["recommendations"], [])
        self.assertFalse(row["broker_execution"])
        self.assertTrue(all(item["source"] for item in row["quality"]))

    def test_unavailable_components_do_not_create_zero_valued_observations(self):
        unavailable = {
            "source": "okx-public", "status": "unavailable",
            "status_label": "UNAVAILABLE", "reason": "provider offline",
        }
        row = build_derivatives_snapshot(
            symbol="BTC-USDT-SWAP",
            funding_payload=unavailable,
            funding_history_payload=unavailable,
            liquidation_payload=unavailable,
            hyperliquid_payload=None,
        )
        self.assertEqual(row["status"], "unavailable")
        self.assertIsNone(row["funding"]["funding_rate"])
        self.assertIsNone(row["funding"]["open_interest_usd"])
        self.assertEqual(row["funding_history"]["observations"], [])
        self.assertEqual(row["liquidations"]["events"], [])
        self.assertIsNone(row["liquidations"]["derived_summary"]["total_notional"])
        self.assertEqual(
            set(row["data_classes"]["unavailable"]),
            {"funding", "funding_history", "liquidations", "hyperliquid"},
        )


class DerivativesApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_route_uses_requested_instrument_and_family(self):
        with patch("app.exchange_intelligence.funding_open_interest",
                   return_value=funding_payload("ETH-USDT-SWAP")) as funding, \
             patch("app.exchange_intelligence.okx_funding_history",
                   return_value=history_payload("ETH-USDT-SWAP")), \
             patch("app.exchange_intelligence.okx_liquidations",
                   return_value=liquidation_payload("ETH-USDT")) as liquidations, \
             patch("app.exchange_intelligence.hyperliquid_funding_open_interest",
                   return_value=hyperliquid_payload("ETH")) as hyperliquid:
            response = self.client.get(
                "/api/research/derivatives/snapshot",
                params={"symbol": "ETH-USDT-SWAP"},
            )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["symbol"], "ETH-USDT-SWAP")
        funding.assert_called_once_with("ETH-USDT-SWAP")
        liquidations.assert_called_once_with("ETH-USDT")
        hyperliquid.assert_called_once_with("ETH")

    def test_invalid_symbol_is_rejected(self):
        response = self.client.get(
            "/api/research/derivatives/snapshot",
            params={"symbol": "https://evil.example"},
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()