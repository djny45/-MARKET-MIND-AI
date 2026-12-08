import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


class _FakeDepthFeed:
    symbols = ("BTCUSDT",)

    def snapshot(self, symbol, limit=20):
        if symbol not in self.symbols:
            raise ValueError("symbol is not configured for this feed")
        return {
            "symbol": symbol,
            "status": "live",
            "source": "binance_spot_public_partialDepth",
            "exchange": "Binance Spot",
            "feed_connected": True,
            "last_message_at": "2026-12-04T00:00:05Z",
            "age_seconds": 0.2,
            "freshness_threshold_seconds": 15,
            "last_update_id": 42,
            "bids": [[100.0, 2.0], [99.0, 3.0], [98.0, 1.0], [97.0, 1.0], [96.0, 1.0], [95.0, 1.0]],
            "asks": [[101.0, 1.0], [102.0, 2.0], [103.0, 1.0], [104.0, 1.0], [105.0, 1.0], [106.0, 1.0]],
            "warning": None,
        }


class _FakeTradeFeed:
    symbols = ("BTCUSDT",)

    def snapshot(self, symbol, limit=500):
        if symbol not in self.symbols:
            raise ValueError("symbol is not configured for this feed")
        trades = [
            {"timestamp": "2026-12-04T00:00:00Z", "price": 100.0, "quantity": 1.0, "aggressor_side": "buy", "source": "binance_spot_public_aggTrade"},
            {"timestamp": "2026-12-04T00:00:01Z", "price": 101.0, "quantity": 2.0, "aggressor_side": "buy", "source": "binance_spot_public_aggTrade"},
            {"timestamp": "2026-12-04T00:00:02Z", "price": 100.5, "quantity": 1.0, "aggressor_side": "sell", "source": "binance_spot_public_aggTrade"},
            {"timestamp": "2026-12-04T00:00:03Z", "price": 100.0, "quantity": 1.0, "aggressor_side": "buy", "source": "binance_spot_public_aggTrade"},
            {"timestamp": "2026-12-04T00:00:04Z", "price": 99.5, "quantity": 1.0, "aggressor_side": "sell", "source": "binance_spot_public_aggTrade"},
        ]
        return {
            "symbol": symbol,
            "status": "live",
            "source": "binance_spot_public_aggTrade",
            "exchange": "Binance Spot",
            "feed_connected": True,
            "last_message_at": "2026-12-04T00:00:05Z",
            "age_seconds": 0.2,
            "freshness_threshold_seconds": 15,
            "trade_count": len(trades),
            "trades": trades,
        }


class LiquidityApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self._previous_depth = getattr(app.state, "binance_public_depth_feed", None)
        self._previous_trades = getattr(app.state, "binance_public_feed", None)
        app.state.binance_public_depth_feed = _FakeDepthFeed()
        app.state.binance_public_feed = _FakeTradeFeed()

    def tearDown(self):
        app.state.binance_public_depth_feed = self._previous_depth
        app.state.binance_public_feed = self._previous_trades

    def test_snapshot_combines_real_feed_observations(self):
        response = self.client.get("/api/research/liquidity/snapshot", params={
            "symbol": "BTCUSDT", "market_group": "crypto", "price_tick": 0.5,
        })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["status"], "live")
        self.assertEqual(payload["sources"]["depth"], "binance_spot_public_partialDepth")
        self.assertEqual(payload["sources"]["trades"], "binance_spot_public_aggTrade")
        self.assertEqual(payload["quote"]["last"], 99.5)
        self.assertEqual(payload["quote"]["source"], "binance_spot_public_aggTrade")
        self.assertEqual(payload["depth"]["metrics"]["best_bid"], 100.0)
        self.assertEqual(payload["depth"]["metrics"]["best_ask"], 101.0)
        self.assertEqual(payload["trades"]["summary"]["trade_count"], 5)
        self.assertTrue(payload["depth"]["metrics"]["heatmap"])
        self.assertTrue(payload["research"]["observations"])
        self.assertEqual(payload["research"]["predictions"], [])
        self.assertFalse(payload["broker_execution"])

    def test_non_crypto_uses_provider_quote_without_order_book(self):
        quote = {
            "symbol": "XAGUSD", "last": 30.5, "status": "historical",
            "source": "siftingio-commodities", "timestamp": "2026-12-04T00:00:00Z",
            "retrieved_at": "2026-12-04T00:00:05Z",
        }
        with patch("app.liquidity_research.provider_quote", return_value=quote):
            response = self.client.get("/api/research/liquidity/snapshot", params={
                "symbol": "XAGUSD", "market_group": "commodities",
            })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["quote"]["source"], "siftingio-commodities")
        self.assertEqual(payload["depth"]["status"], "unavailable")
        self.assertEqual(payload["trades"]["status"], "unavailable")
        self.assertNotIn("heatmap", payload["depth"])
        self.assertFalse(payload["research"]["recommendations"])

    def test_unconfigured_crypto_feed_returns_unavailable_not_synthetic(self):
        app.state.binance_public_depth_feed = None
        app.state.binance_public_feed = None
        with patch("app.liquidity_research.provider_quote", return_value=None), \
             patch("app.exchange_intelligence.order_book_levels", return_value={
                 "source": "okx-public", "status": "unavailable", "bids": [], "asks": [],
                 "reason": "test offline",
             }):
            response = self.client.get("/api/research/liquidity/snapshot", params={
                "symbol": "BTCUSDT", "market_group": "crypto",
            })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["status"], "unavailable")
        self.assertIsNone(payload["quote"])
        self.assertEqual(payload["depth"]["status"], "unavailable")
        self.assertEqual(payload["trades"]["status"], "unavailable")

    def test_okx_depth_fallback_is_labelled_historical(self):
        app.state.binance_public_depth_feed = None
        app.state.binance_public_feed = None
        okx_depth = {
            "source": "okx-public",
            "symbol": "BTC-USDT",
            "status": "historical",
            "status_label": "HISTORICAL",
            "retrieved_at": "2026-12-04T00:00:05Z",
            "bids": [[100.0, 2.0], [99.0, 3.0], [98.0, 1.0], [97.0, 1.0], [96.0, 1.0], [95.0, 1.0]],
            "asks": [[101.0, 1.0], [102.0, 2.0], [103.0, 1.0], [104.0, 1.0], [105.0, 1.0], [106.0, 1.0]],
        }
        with patch("app.liquidity_research.provider_quote", return_value=None), \
             patch("app.exchange_intelligence.order_book_levels", return_value=okx_depth):
            response = self.client.get("/api/research/liquidity/snapshot", params={
                "symbol": "BTCUSDT", "market_group": "crypto",
            })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["status"], "historical")
        self.assertEqual(payload["sources"]["depth"], "okx-public")
        self.assertEqual(payload["depth"]["status"], "historical")
        self.assertEqual(payload["quote"]["status"], "historical")
        self.assertEqual(payload["quote"]["source"], "okx-public")
        self.assertEqual(payload["depth"]["metrics"]["best_bid"], 100.0)
        self.assertEqual(payload["depth"]["metrics"]["best_ask"], 101.0)
        self.assertTrue(payload["depth"]["metrics"]["heatmap"])
        self.assertEqual(payload["trades"]["status"], "unavailable")

    def test_invalid_market_group_is_rejected(self):
        response = self.client.get("/api/research/liquidity/snapshot", params={
            "symbol": "BTCUSDT", "market_group": "unknown",
        })
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()