import asyncio
import json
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
        feed._status.update({
            "state": "connected",
            "connected": True,
            "last_event_at": "2026-12-04T00:00:01Z",
            "sequence_integrity": "continuous_since_first_event",
        })
        self.assertEqual(feed.status(source_attested=False)["data_status"], "unattested")
        self.assertFalse(feed.status(source_attested=False)["live_claim_allowed"])
        self.assertEqual(feed.status(source_attested=True)["data_status"], "live")
        feed._status["sequence_integrity"] = "gap_detected"
        self.assertEqual(feed.status(source_attested=True)["data_status"], "degraded")
        self.assertFalse(feed.status(source_attested=True)["live_claim_allowed"])


class BinancePublicFeedRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_feed_consumes_public_message_and_buffers_normalized_trade(self):
        class FakeSocket:
            def __init__(self, feed):
                self.feed = feed
                self.sent = False

            def __aiter__(self):
                return self

            async def __anext__(self):
                if self.sent:
                    raise StopAsyncIteration
                self.sent = True
                asyncio.get_running_loop().call_soon(self.feed._stop_event.set)
                return json.dumps(event(m=False))

        class FakeConnection:
            def __init__(self, feed):
                self.socket = FakeSocket(feed)

            async def __aenter__(self):
                return self.socket

            async def __aexit__(self, exc_type, exc, tb):
                return False

        feed = BinanceSpotPublicFeed(
            ["BTCUSDT"],
            connect=lambda url, **kwargs: FakeConnection(feed),
        )
        await feed.start()
        await asyncio.wait_for(feed._task, timeout=1)
        trades = feed.recent_trades("BTCUSDT", 10)
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["aggressor_side"], "buy")
        self.assertEqual(feed.status()["state"], "stopped")
        await feed.stop()

    def test_websocket_url_is_public_aggregate_trade_stream(self):
        feed = BinanceSpotPublicFeed(["BTCUSDT", "ETHUSDT"])
        self.assertEqual(
            feed.websocket_url,
            "wss://stream.binance.com:9443/stream?streams=btcusdt@aggTrade/ethusdt@aggTrade",
        )
 
    async def test_feed_detects_aggregate_trade_sequence_gaps(self):
        class FakeSocket:
            def __init__(self, feed):
                self.feed = feed
                self.index = 0
                self.ids = [99, 100, 102]

            def __aiter__(self):
                return self

            async def __anext__(self):
                if self.index >= len(self.ids):
                    raise StopAsyncIteration
                current = self.ids[self.index]
                self.index += 1
                if self.index == len(self.ids):
                    asyncio.get_running_loop().call_soon(self.feed._stop_event.set)
                return json.dumps(event(a=current, f=current, l=current))

        class FakeConnection:
            def __init__(self, feed):
                self.socket = FakeSocket(feed)

            async def __aenter__(self):
                return self.socket

            async def __aexit__(self, exc_type, exc, tb):
                return False

        feed = BinanceSpotPublicFeed(["BTCUSDT"], connect=lambda url, **kwargs: FakeConnection(feed))
        await feed.start()
        await asyncio.wait_for(feed._task, timeout=1)
        self.assertEqual(feed._status["sequence_gap_count"], 1)
        self.assertEqual(feed._status["sequence_integrity"], "gap_detected")
        self.assertEqual(feed.status(source_attested=True)["data_status"], "degraded")
        self.assertFalse(feed.status(source_attested=True)["live_claim_allowed"])
        await feed.stop()

    async def test_feed_discards_duplicate_aggregate_trade_ids(self):
        class FakeSocket:
            def __init__(self, feed):
                self.feed = feed
                self.index = 0
                self.ids = [99, 99, 100]

            def __aiter__(self):
                return self

            async def __anext__(self):
                if self.index >= len(self.ids):
                    raise StopAsyncIteration
                current = self.ids[self.index]
                self.index += 1
                if self.index == len(self.ids):
                    asyncio.get_running_loop().call_soon(self.feed._stop_event.set)
                return json.dumps(event(a=current, f=current, l=current))

        class FakeConnection:
            def __init__(self, feed):
                self.socket = FakeSocket(feed)

            async def __aenter__(self):
                return self.socket

            async def __aexit__(self, exc_type, exc, tb):
                return False

        feed = BinanceSpotPublicFeed(["BTCUSDT"], connect=lambda url, **kwargs: FakeConnection(feed))
        await feed.start()
        await asyncio.wait_for(feed._task, timeout=1)
        self.assertEqual(feed._status["duplicate_count"], 1)
        self.assertEqual(len(feed.recent_trades("BTCUSDT", 10)), 2)
        await feed.stop()


class BinanceFeedApiBoundaryTests(unittest.TestCase):
    def test_status_is_unavailable_when_feed_is_not_enabled(self):
        from backend.app.main import app, binance_public_orderflow_status
        previous = getattr(app.state, "binance_public_feed", None)
        app.state.binance_public_feed = None
        try:
            result = binance_public_orderflow_status()
            self.assertEqual(result["state"], "disabled")
            self.assertEqual(result["data_status"], "unavailable")
            self.assertFalse(result["live_claim_allowed"])
            self.assertFalse(result["broker_execution"])
        finally:
            app.state.binance_public_feed = previous

    def test_trade_endpoint_returns_503_when_feed_is_disabled(self):
        from fastapi import HTTPException
        from backend.app.main import app, binance_public_orderflow_trades
        previous = getattr(app.state, "binance_public_feed", None)
        app.state.binance_public_feed = None
        try:
            with self.assertRaises(HTTPException) as error:
                binance_public_orderflow_trades("BTCUSDT", 20)
            self.assertEqual(error.exception.status_code, 503)
        finally:
            app.state.binance_public_feed = previous


if __name__ == "__main__":
    unittest.main()
