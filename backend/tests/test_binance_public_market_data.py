import unittest

from backend.app.binance_public_market_data import (
    SOURCE,
    MarketDataNormalizationError,
    normalize_binance_spot_agg_trade,
    normalize_binance_spot_agg_trade_batch,
)


class BinancePublicMarketDataTests(unittest.TestCase):
    def setUp(self):
        self.event = {
            "e": "aggTrade",
            "E": 1796342400123,
            "s": "BTCUSDT",
            "a": 123456,
            "p": "64000.125",
            "q": "0.025",
            "T": 1796342400000,
            "m": True,
            "M": True,
        }

    def test_buyer_maker_true_means_sell_aggressor(self):
        row = normalize_binance_spot_agg_trade(self.event)
        self.assertEqual(row["aggressor_side"], "sell")
        self.assertEqual(row["price"], 64000.125)
        self.assertEqual(row["quantity"], 0.025)
        self.assertEqual(row["timestamp"], "2026-12-04T00:00:00.000Z")
        self.assertEqual(row["source_event_timestamp"], "2026-12-04T00:00:00.123Z")
        self.assertEqual(row["exchange_trade_id"], 123456)
        self.assertTrue(row["market_data_only"])
        self.assertTrue(row["research_only"])
        self.assertFalse(row["broker_execution"])

    def test_source_label_matches_the_aggtrade_feed_contract(self):
        self.assertEqual(SOURCE, "binance_spot_public_aggTrade")
        self.assertEqual(normalize_binance_spot_agg_trade(self.event)["source"], SOURCE)

    def test_buyer_maker_false_means_buy_aggressor(self):
        row = normalize_binance_spot_agg_trade({**self.event, "m": False})
        self.assertEqual(row["aggressor_side"], "buy")

    def test_rejects_non_aggregate_trade_event(self):
        with self.assertRaisesRegex(MarketDataNormalizationError, "aggTrade"):
            normalize_binance_spot_agg_trade({**self.event, "e": "trade"})

    def test_rejects_missing_required_field(self):
        event = dict(self.event)
        del event["m"]
        with self.assertRaisesRegex(MarketDataNormalizationError, "m"):
            normalize_binance_spot_agg_trade(event)

    def test_rejects_non_boolean_buyer_maker_flag(self):
        with self.assertRaisesRegex(MarketDataNormalizationError, "boolean"):
            normalize_binance_spot_agg_trade({**self.event, "m": "true"})

    def test_rejects_non_positive_or_non_finite_price_and_quantity(self):
        for field, value in (("p", "0"), ("p", "NaN"), ("q", "-1"), ("q", "Infinity")):
            with self.subTest(field=field, value=value):
                with self.assertRaises(MarketDataNormalizationError):
                    normalize_binance_spot_agg_trade({**self.event, field: value})

    def test_rejects_invalid_ids_and_timestamps(self):
        for field, value in (("a", True), ("a", -1), ("T", "1796342400000"), ("E", 0)):
            with self.subTest(field=field, value=value):
                with self.assertRaises(MarketDataNormalizationError):
                    normalize_binance_spot_agg_trade({**self.event, field: value})

    def test_batch_rejects_duplicate_exchange_ids(self):
        with self.assertRaisesRegex(MarketDataNormalizationError, "duplicate"):
            normalize_binance_spot_agg_trade_batch([self.event, self.event])

    def test_batch_preserves_symbol_scoped_trade_ids(self):
        second = {**self.event, "s": "ETHUSDT"}
        rows = normalize_binance_spot_agg_trade_batch([self.event, second])
        self.assertEqual([row["symbol"] for row in rows], ["BTCUSDT", "ETHUSDT"])

    def test_batch_is_atomic_on_invalid_event(self):
        with self.assertRaises(MarketDataNormalizationError):
            normalize_binance_spot_agg_trade_batch([self.event, {**self.event, "m": None}])


if __name__ == "__main__":
    unittest.main()
