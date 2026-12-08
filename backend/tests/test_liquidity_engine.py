import unittest

from backend.app.liquidity_engine import (
    order_book_metrics,
    research_observations,
    trade_metrics,
)
from backend.app.liquidity_research import build_liquidity_snapshot


BIDS = [
    [100.0, 2.0],
    [99.5, 3.0],
    [99.0, 5.0],
    [98.5, 1.0],
    [98.0, 8.0],
    [97.5, 1.0],
]
ASKS = [
    [100.5, 1.0],
    [101.0, 4.0],
    [101.5, 2.0],
    [102.0, 1.0],
    [102.5, 7.0],
    [103.0, 1.0],
]

TRADES = [
    {"timestamp": "2026-12-04T00:00:00Z", "price": 100.0, "quantity": 1.0, "aggressor_side": "buy", "source": "test-exchange"},
    {"timestamp": "2026-12-04T00:00:01Z", "price": 100.5, "quantity": 2.0, "aggressor_side": "sell", "source": "test-exchange"},
    {"timestamp": "2026-12-04T00:00:02Z", "price": 101.0, "quantity": 5.0, "aggressor_side": "buy", "source": "test-exchange"},
    {"timestamp": "2026-12-04T00:00:03Z", "price": 100.0, "quantity": 1.0, "aggressor_side": "sell", "source": "test-exchange"},
    {"timestamp": "2026-12-04T00:00:04Z", "price": 99.5, "quantity": 1.0, "aggressor_side": "sell", "source": "test-exchange"},
]


class LiquidityEngineTests(unittest.TestCase):
    def test_order_book_metrics_are_derived_from_levels(self):
        metrics = order_book_metrics(BIDS, ASKS, depth_levels=6, heatmap_bins=4)
        self.assertEqual(metrics["best_bid"], 100.0)
        self.assertEqual(metrics["best_ask"], 100.5)
        self.assertEqual(metrics["spread"], 0.5)
        self.assertEqual(metrics["bid_depth"], 20.0)
        self.assertEqual(metrics["ask_depth"], 16.0)
        self.assertEqual(metrics["imbalance"], (20.0 - 16.0) / 36.0)
        self.assertEqual(metrics["pressure"], "bid")
        self.assertEqual(sum(bucket["bid_volume"] for bucket in metrics["heatmap"]), 20.0)
        self.assertEqual(sum(bucket["ask_volume"] for bucket in metrics["heatmap"]), 16.0)
        self.assertEqual(sum(bucket["level_count"] for bucket in metrics["heatmap"]), 12)

    def test_large_levels_are_relative_to_snapshot(self):
        metrics = order_book_metrics(BIDS, ASKS, depth_levels=6, heatmap_bins=4)
        self.assertTrue(metrics["large_orders"])
        self.assertTrue(all(item["threshold"] > 0 for item in metrics["large_orders"]))
        self.assertTrue(all("relative to this snapshot only" in item["observation"] for item in metrics["large_orders"]))

    def test_rejects_crossed_or_empty_books(self):
        with self.assertRaisesRegex(ValueError, "best bid"):
            order_book_metrics([[101, 1]], [[100, 1]])
        with self.assertRaises(ValueError):
            order_book_metrics([], [[100, 1]])

    def test_equal_sized_levels_are_not_flagged_as_large(self):
        metrics = order_book_metrics(
            [[100, 1], [99, 1], [98, 1], [97, 1], [96, 1], [95, 1]],
            [[101, 1], [102, 1], [103, 1], [104, 1], [105, 1], [106, 1]],
            depth_levels=6,
            heatmap_bins=4,
        )
        self.assertEqual(metrics["large_orders"], [])

    def test_trade_metrics_use_aggressor_sides_and_actual_prices(self):
        summary = trade_metrics(TRADES, price_tick=0.5)
        self.assertEqual(summary["trade_count"], 5)
        self.assertEqual(summary["buy_volume"], 6.0)
        self.assertEqual(summary["sell_volume"], 4.0)
        self.assertEqual(summary["delta"], 2.0)
        self.assertEqual(summary["pressure_label"], "buy")
        self.assertEqual(summary["first_price"], 100.0)
        self.assertEqual(summary["last_price"], 99.5)
        self.assertEqual(summary["vwap"], (100 + 201 + 505 + 100 + 99.5) / 10)
        self.assertTrue(summary["buckets"])

    def test_research_observations_are_not_predictions(self):
        metrics = order_book_metrics(BIDS, ASKS, depth_levels=6, heatmap_bins=4)
        trades = trade_metrics(TRADES, price_tick=0.5)
        research = research_observations(
            symbol="BTCUSDT", depth_metrics=metrics, trade_summary=trades,
            depth_status="live", trade_status="live",
        )
        self.assertEqual(research["predictions"], [])
        self.assertEqual(research["recommendations"], [])
        self.assertTrue(research["observations"])
        self.assertTrue(all(item["kind"] == "observation" for item in research["observations"]))
        self.assertEqual(research["agent"]["department"], "volume_liquidity")

    def test_unavailable_snapshot_has_no_synthetic_values(self):
        snapshot = build_liquidity_snapshot(
            symbol="BTCUSDT", market_group="crypto",
            depth_payload=None, trade_payload=None,
        )
        self.assertEqual(snapshot["status"], "unavailable")
        self.assertIsNone(snapshot["quote"])
        self.assertEqual(snapshot["depth"]["status"], "unavailable")
        self.assertEqual(snapshot["trades"]["status"], "unavailable")
        self.assertEqual(snapshot["research"]["predictions"], [])
        self.assertEqual(snapshot["research"]["recommendations"], [])
        self.assertFalse(snapshot["broker_execution"])
        self.assertNotIn("last", snapshot["quote"] or {})

    def test_non_crypto_quote_has_no_order_book_or_trades(self):
        snapshot = build_liquidity_snapshot(
            symbol="XAGUSD", market_group="commodities",
            quote_payload={
                "symbol": "XAGUSD", "last": 30.5, "status": "historical",
                "source": "siftingio-commodities", "timestamp": "2026-12-04T00:00:00Z",
                "retrieved_at": "2026-12-04T00:00:05Z",
            },
        )
        self.assertEqual(snapshot["status"], "unavailable")
        self.assertEqual(snapshot["quote"]["last"], 30.5)
        self.assertEqual(snapshot["depth"]["status"], "unavailable")
        self.assertEqual(snapshot["trades"]["status"], "unavailable")
        self.assertNotIn("heatmap", snapshot["depth"])


if __name__ == "__main__":
    unittest.main()