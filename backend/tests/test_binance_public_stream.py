import unittest

from backend.app.binance_public_stream import (
    BinanceSpotPublicFeed, SOURCE_ID, normalize_agg_trade,
)


def event(**overrides):
    payload = {
        "e": "aggTrade", "E": 1796342400123, "s": "BTCUSDT", "a": 99,
        "p": "65000.25", "q": "0.125", "f": 98, "l": 99,
        "T": 1796342400000, "m": True, "M": True,
    }
    payload.update(overrides)
    return payload


class BinanceAggTradeNormalizationTests(unittest.TestCase):
    def test_buyer_is_maker_means_sell_aggressor(self):
        trade = normalize_agg_trade(event(), received_at="2026-12-04T00:00:01Z")
        self.assertEqual(trade["aggressor_side"], "sell")
        self.assertTrue(trade["buyer_is_market_maker"])
        self.assertEqual(trade["price"], 65000.25)
        self.assertEqual(trade["quantity"], 0.125)
        self.assertEqual(trade["source"], SOURCE_ID)
        self.assertEqual(trade["venue"], "BINANCE_SPOT")
        self.assertEqual(trade["timestamp"], "2026-12-04T00:00:00Z")
        self.assertEqual(trade["received_at"], "2026-12-04T00:00:01Z")

    def test_buyer_taker_means_buy_aggressor(self):
        self.assertEqual(normalize_agg_trade(event(m=False))["aggressor_side"], "buy")

    def test_accepts_combined_stream_envelope(self):
        trade = normalize_agg_trade({"stream": "btcusdt@aggTrade", "data": event(m=False)})
        self.assertEqual(trade["symbol"], "BTCUSDT")

    def test_rejects_wrong_event_type(self):
        with self.assertRaisesRegex(ValueError, "not a Binance aggregate-trade"):
            normalize_agg_trade(event(e="ticker"))

    def test_rejects_missing_or_invalid_maker_flag(self):
        with self.assertRaisesRegex(ValueError, "must be boolean"):
            normalize_agg_trade(event(m="false"))

    def test_rejects_invalid_prices_and_quantities(self):
        for key, value in (("p", "NaN"), ("p", "0"), ("q", "Infinity"), ("q", "-1")):
            with self.subTest(key=key, value=value):
                with self.assertRaises(ValueError):
                    normalize_agg_trade(event(**{key: value}))

    def test_rejects_invalid_trade_sequence_ids(self):
        with self.assertRaisesRegex(ValueError, "last trade id"):
            normalize_agg_trade(event(f=110, l=109))

    def test_rejects_invalid_symbol(self):
        with self.assertRaisesRegex(ValueError, "symbol"):
            normalize_agg_trade(event(s="../bad"))

    def test_feed_validates_symbols_and_bounds_buffer(self):
        with self.assertRaisesRegex(ValueError, "symbol"):
            BinanceSpotPublicFeed(["BTCUSDT/../"])
        with self.assertRaisesRegex(ValueError, "max_buffer"):
            BinanceSpotPublicFeed(["BTCUSDT"], max_buffer=0)

    def test_feed_status_never_claims_live_without_attestation(self):
        feed = BinanceSpotPublicFeed(["BTCUSDT"])
        feed._status.update({"state": "connected", "connected": True})
        self.assertEqual(feed.status(source_attested=False)["data_status"], "unattested")
        self.assertFalse(feed.status(source_attested=False)["live_claim_allowed"])
        self.assertEqual(feed.status(source_attested=True)["data_status"], "live")


if __name__ == "__main__":
    unittest.main()
