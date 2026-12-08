import json
import unittest
from unittest.mock import patch

from backend.app.binance_public_depth import (
    BinancePublicDepthFeed,
    normalize_binance_partial_depth,
)


class _FailingConnection:
    def __init__(self, feed):
        self.feed = feed

    async def __aenter__(self):
        self.feed._stop.set()
        raise OSError("simulated disconnect")

    async def __aexit__(self, exc_type, exc, tb):
        return False


class BinancePublicDepthTests(unittest.TestCase):
    def setUp(self):
        self.feed = BinancePublicDepthFeed(("BTCUSDT", "ETHUSDT"))
        self.message = {
            "lastUpdateId": 12345,
            "bids": [["64000.10", "1.5"], ["64000.00", "2.0"], ["63999.50", "0"]],
            "asks": [["64000.20", "1.0"], ["64000.30", "3.0"]],
        }

    def test_normalizes_partial_depth_and_drops_zero_quantity(self):
        row = normalize_binance_partial_depth(self.message, expected_symbol="BTCUSDT")
        self.assertEqual(row["symbol"], "BTCUSDT")
        self.assertEqual(row["last_update_id"], 12345)
        self.assertEqual(row["bids"], [[64000.10, 1.5], [64000.00, 2.0]])
        self.assertEqual(row["asks"], [[64000.20, 1.0], [64000.30, 3.0]])
        self.assertEqual(row["source"], "binance_spot_public_partialDepth")
        self.assertFalse(row["broker_execution"])

    def test_combined_stream_envelope_uses_stream_symbol(self):
        raw = json.dumps({"stream": "btcusdt@depth20@100ms", "data": self.message})
        row = self.feed.ingest_message(raw)
        self.assertEqual(row["symbol"], "BTCUSDT")
        self.assertEqual(row["last_update_id"], 12345)

    def test_rejects_crossed_books_and_malformed_levels(self):
        with self.assertRaisesRegex(ValueError, "crossed"):
            normalize_binance_partial_depth(
                {"lastUpdateId": 1, "bids": [[101, 1]], "asks": [[100, 1]]},
                expected_symbol="BTCUSDT",
            )
        with self.assertRaisesRegex(ValueError, "must"):
            normalize_binance_partial_depth(
                {"lastUpdateId": 1, "bids": [["bad", 1]], "asks": [[101, 1]]},
                expected_symbol="BTCUSDT",
            )

    def test_rejects_unconfigured_symbols(self):
        raw = json.dumps({"stream": "bnbusdt@depth20@100ms", "data": self.message})
        with self.assertRaisesRegex(ValueError, "not configured"):
            self.feed.ingest_message(raw)

    def test_snapshot_marks_unavailable_until_message_arrives(self):
        snapshot = self.feed.snapshot("BTCUSDT")
        self.assertEqual(snapshot["status"], "unavailable")
        self.assertEqual(snapshot["bids"], [])
        self.assertEqual(snapshot["asks"], [])
        self.assertFalse(snapshot["feed_connected"])

    def test_snapshot_marks_stale_without_connection(self):
        self.feed.ingest_message(json.dumps({"stream": "btcusdt@depth20@100ms", "data": self.message}))
        snapshot = self.feed.snapshot("BTCUSDT")
        self.assertEqual(snapshot["status"], "stale")
        self.assertEqual(snapshot["last_update_id"], 12345)
        self.assertFalse(snapshot["feed_connected"])

    def test_snapshot_is_live_only_when_connected_and_fresh(self):
        self.feed._connected = True
        self.feed.ingest_message(json.dumps({"stream": "btcusdt@depth20@100ms", "data": self.message}))
        snapshot = self.feed.snapshot("BTCUSDT")
        self.assertEqual(snapshot["status"], "live")
        self.assertEqual(snapshot["freshness_threshold_seconds"], 15)
        self.assertEqual(snapshot["age_seconds"], 0.0)
        self.assertEqual(snapshot["last_update_id"], 12345)

    def test_snapshot_becomes_stale_when_message_ages(self):
        self.feed._connected = True
        self.feed.ingest_message(json.dumps({"stream": "btcusdt@depth20@100ms", "data": self.message}))
        self.feed._last_message_monotonic_by_symbol["BTCUSDT"] -= 60
        snapshot = self.feed.snapshot("BTCUSDT")
        self.assertEqual(snapshot["status"], "stale")

    def test_snapshot_rejects_bad_symbol_and_limit(self):
        with self.assertRaises(ValueError):
            self.feed.snapshot("BNBUSDT")
        with self.assertRaises(ValueError):
            self.feed.snapshot("BTCUSDT", 0)

    def test_reconnect_after_disconnect_is_counted(self):
        import asyncio
        import websockets

        async def run():
            with patch.object(websockets, "connect", return_value=_FailingConnection(self.feed)):
                await self.feed._run()

        asyncio.run(run())
        self.assertEqual(self.feed._reconnect_count, 1)
        self.assertEqual(self.feed._last_error_type, "OSError")
        self.assertFalse(self.feed._connected)


if __name__ == "__main__":
    unittest.main()