import unittest

from backend.app.orderflow_research import aggregate_trade_footprint, order_book_imbalance


class OrderFlowResearchTests(unittest.TestCase):
    def setUp(self):
        self.trades = [
            {"timestamp": "2026-12-01T10:00:01Z", "price": 100.0, "quantity": 2.0, "aggressor_side": "buy"},
            {"timestamp": "2026-12-01T10:00:05Z", "price": 100.0, "quantity": 1.0, "aggressor_side": "sell"},
            {"timestamp": "2026-12-01T10:01:01Z", "price": 101.0, "quantity": 3.0, "aggressor_side": "buy"},
        ]

    def test_footprint_aggregates_bid_ask_volume_and_delta(self):
        result = aggregate_trade_footprint(self.trades, price_tick=1.0, bucket_seconds=60)
        self.assertEqual(result["summary"]["buy_volume"], 5.0)
        self.assertEqual(result["summary"]["sell_volume"], 1.0)
        self.assertEqual(result["summary"]["delta"], 4.0)
        self.assertEqual(result["summary"]["trade_count"], 3)
        self.assertEqual(result["buckets"][0]["price_levels"][0]["delta"], 1.0)

    def test_cumulative_delta_carries_across_time_buckets(self):
        result = aggregate_trade_footprint(self.trades, price_tick=1.0, bucket_seconds=60)
        self.assertEqual(result["buckets"][0]["cumulative_delta"], 1.0)
        self.assertEqual(result["buckets"][1]["cumulative_delta"], 4.0)

    def test_invalid_aggressor_side_is_rejected(self):
        bad = [dict(self.trades[0], aggressor_side="unknown")]
        with self.assertRaisesRegex(ValueError, "aggressor_side"):
            aggregate_trade_footprint(bad, price_tick=1.0)

    def test_timezone_naive_timestamp_is_rejected(self):
        bad = [dict(self.trades[0], timestamp="2026-12-01T10:00:00")]
        with self.assertRaisesRegex(ValueError, "timezone"):
            aggregate_trade_footprint(bad, price_tick=1.0)

    def test_invalid_tick_size_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "positive"):
            aggregate_trade_footprint(self.trades, price_tick=0)

    def test_level2_imbalance_uses_real_depth_inputs(self):
        result = order_book_imbalance(
            [[100.0, 8.0], [99.5, 4.0]],
            [[100.5, 6.0], [101.0, 2.0]],
            depth_levels=2,
        )
        self.assertEqual(result["bid_depth"], 12.0)
        self.assertEqual(result["ask_depth"], 8.0)
        self.assertAlmostEqual(result["imbalance"], 0.2)
        self.assertEqual(result["mid_price"], 100.25)

    def test_crossed_book_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "best bid"):
            order_book_imbalance([[101.0, 2.0]], [[100.5, 3.0]])

    def test_output_is_research_only(self):
        result = aggregate_trade_footprint(self.trades, price_tick=1.0)
        self.assertTrue(result["research_only"])
        self.assertFalse(result["broker_execution"])


if __name__ == "__main__":
    unittest.main()
