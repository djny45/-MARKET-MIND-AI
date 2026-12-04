import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


class TerminalResearchBarsAPITests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_get_reads_stored_bars_without_provider_ingestion(self):
        stored = {
            "bars": [],
            "count": 0,
            "source": None,
            "sources": [],
            "status": None,
            "statuses": [],
            "retrieved_at": None,
            "first_timestamp": None,
            "last_timestamp": None,
        }
        with patch("app.main.market_store.get_bars", return_value=stored) as read, \
             patch("app.main.ingest_four_market_bars") as ingest:
            response = self.client.get(
                "/api/terminal/research-bars",
                params={"symbol": "BTCUSD", "market_group": "crypto", "interval": "15m"},
            )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertFalse(payload["available"])
        self.assertEqual(payload["bars"], [])
        self.assertIn("No provider request", payload["data_note"])
        read.assert_called_once_with("BTCUSD", "15m", 500)
        ingest.assert_not_called()

    def test_post_explicitly_refreshes_and_persists_historical_bars(self):
        empty = {
            "bars": [],
            "count": 0,
            "source": None,
            "sources": [],
            "status": None,
            "statuses": [],
            "retrieved_at": None,
            "first_timestamp": None,
            "last_timestamp": None,
        }
        stored = {
            "bars": [{
                "timestamp": "2026-12-03T00:00:00+00:00",
                "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0,
                "volume": 0.0, "status": "historical",
                "source": "coingecko-public",
                "retrieved_at": "2026-12-04T00:00:00+00:00",
            }],
            "count": 1,
            "source": "coingecko-public",
            "sources": ["coingecko-public"],
            "status": "historical",
            "statuses": ["historical"],
            "retrieved_at": "2026-12-04T00:00:00+00:00",
            "first_timestamp": "2026-12-03T00:00:00+00:00",
            "last_timestamp": "2026-12-03T00:00:00+00:00",
        }
        ingestion = {
            "source": "coingecko-public",
            "status": "historical",
            "retrieved_at": "2026-12-04T00:00:00+00:00",
            "warnings": ["Volume not provided by public OHLC endpoint."],
        }
        with patch("app.main.market_store.get_bars", return_value=stored) as read, \
             patch("app.main.ingest_four_market_bars", return_value=ingestion) as ingest:
            response = self.client.post(
                "/api/terminal/research-bars",
                params={"symbol": "BTCUSD", "market_group": "crypto", "interval": "15m"},
            )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertTrue(payload["available"])
        self.assertEqual(payload["status"], "historical")
        self.assertEqual(payload["bars"][0]["source"], "coingecko-public")
        self.assertFalse(payload["execution"]["broker_execution"])
        ingest.assert_called_once_with("BTCUSD", "crypto", "15m", 500, "")
        read.assert_called_once_with("BTCUSD", "15m", 500)

    def test_rejects_invalid_group_without_provider_call(self):
        with patch("app.main.market_store.get_bars") as read, \
             patch("app.main.ingest_four_market_bars") as ingest:
            response = self.client.get(
                "/api/terminal/research-bars",
                params={"symbol": "BTCUSD", "market_group": "unknown"},
            )
        self.assertEqual(response.status_code, 400)
        read.assert_not_called()
        ingest.assert_not_called()


if __name__ == "__main__":
    unittest.main()
