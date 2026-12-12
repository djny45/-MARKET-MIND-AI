import json
import unittest

from backend.app.binance_public_feed import BinancePublicTradeFeed, configured_symbols


class BinancePublicFeedTests(unittest.TestCase):
    def setUp(self):
        self.feed = BinancePublicTradeFeed(("BTCUSDT", "ETHUSDT"))
        self.event = {
            "e": "aggTrade", "E": 1796342400123, "s": "BTCUSDT",
            "a": 123456, "p": "64000.125", "q": "0.025",
            "T": 1796342400000, "m": True, "M": True,
        }

    def test_configured_symbols_are_normalized_and_deduplicated(self):
        self.assertEqual(configured_symbols("btcusdt, ETHUSDT,btcusdt"), ("BTCUSDT", "ETHUSDT"))

    def test_rejects_empty_or_invalid_symbol_configuration(self):
        for value in ("", "BTC/USDT", "," , ",".join(f"COIN{i}" for i in range(21))):
            with self.subTest(value=value), self.assertRaises(ValueError):
                configured_symbols(value)

    def test_ingests_raw_aggtrade_and_preserves_provenance(self):
        row = self.feed.ingest_message(json.dumps(self.event))
        self.assertEqual(row["symbol"], "BTCUSDT")
        self.assertEqual(row["aggressor_side"], "sell")
        self.assertEqual(row["source"], "binance_spot_public_aggTrade")
        self.assertTrue(row["research_only"])
        self.assertFalse(row["broker_execution"])

    def test_ingests_combined_stream_envelope(self):
        row = self.feed.ingest_message(json.dumps({"stream": "btcusdt@aggTrade", "data": self.event}))
        self.assertEqual(row["exchange_trade_id"], 123456)

    def test_rejects_unconfigured_symbols_and_malformed_messages(self):
        with self.assertRaisesRegex(ValueError, "not configured"):
            self.feed.ingest_message(json.dumps({**self.event, "s": "BNBUSDT"}))
        with self.assertRaises(ValueError):
            self.feed.ingest_message("not-json")

    def test_snapshot_is_unavailable_until_feed_is_connected_and_fresh(self):
        self.feed.ingest_message(json.dumps(self.event))
        snapshot = self.feed.snapshot("BTCUSDT")
        self.assertEqual(snapshot["status"], "stale")
        self.assertFalse(snapshot["feed_connected"])
        self.assertEqual(snapshot["trade_count"], 1)
        self.assertTrue(snapshot["research_only"])


    def test_freshness_is_tracked_per_symbol(self):
        self.feed._connected = True
        self.feed.ingest_message(json.dumps(self.event))
        self.assertEqual(self.feed.snapshot("BTCUSDT")["status"], "live")
        self.assertEqual(self.feed.snapshot("ETHUSDT")["status"], "unavailable")

    def test_snapshot_rejects_unconfigured_symbol_and_bad_limit(self):
        with self.assertRaises(ValueError):
            self.feed.snapshot("BNBUSDT")
        with self.assertRaises(ValueError):
            self.feed.snapshot("BTCUSDT", 501)


if __name__ == "__main__":
    unittest.main()
