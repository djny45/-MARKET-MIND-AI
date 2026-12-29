"""Tests for Binance Spot + USD-M Futures read-only adapter (Issue #140)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import unittest

from app.binance_market_adapter import (
    BinancePublicMarketAdapter,
    FUTURES_PROVIDER_NAME,
    SPOT_PROVIDER_NAME,
    binance_market_capabilities,
    classify_binance_instrument,
)
from app.market_data import DataStatus
from app.provider_adapters import ADAPTERS, adapter_manifest
from app.provider_policy import ProviderLimiter


class BinanceSpotAndFuturesAdapterTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 29, 12, 0, 10, tzinfo=timezone.utc)
        self.event_ms = int((self.now - timedelta(seconds=5)).timestamp() * 1000)
        self._clock = [1000.0]
        self.limiter = ProviderLimiter(
            clock=lambda: self._clock[0],
            sleep=lambda dt: self._clock.__setitem__(0, self._clock[0] + dt),
        )

    def _adapter(self, responder):
        return BinancePublicMarketAdapter(fetcher=responder, limiter=self.limiter)

    def test_distinguishes_spot_perpetual_and_dated_contracts(self):
        spot = classify_binance_instrument("BTCUSDT", "spot")
        perp = classify_binance_instrument("BTCUSDT", "usdm_futures")
        dated = classify_binance_instrument("BTCUSDT_260925", "usdm_futures")
        self.assertEqual(spot["canonical_instrument_id"], "binance:spot:BTCUSDT")
        self.assertEqual(perp["canonical_instrument_id"], "binance:usdm_perp:BTCUSDT")
        self.assertEqual(dated["canonical_instrument_id"], "binance:usdm_dated:BTCUSDT_260925")
        self.assertEqual(spot["contract_type"], "spot")
        self.assertEqual(perp["contract_type"], "perpetual")
        self.assertEqual(dated["contract_type"], "dated_future")
        with self.assertRaises(ValueError):
            classify_binance_instrument("BTCUSDT_260925", "spot")
        with self.assertRaises(ValueError):
            classify_binance_instrument("bad symbol!", "spot")

    def test_spot_ticker_book_klines_trades_depth_and_exchange_info(self):
        def _responder(url, headers, timeout):
            self.assertNotIn("X-MBX-APIKEY", headers)
            self.assertNotIn("Authorization", headers)
            if "/ticker/24hr" in url:
                return 200, {}, json.dumps({
                    "symbol": "BTCUSDT", "lastPrice": "95100.5", "priceChangePercent": "1.25",
                    "highPrice": "96000", "lowPrice": "94000", "volume": "1200", "quoteVolume": "114000000",
                    "closeTime": self.event_ms,
                }).encode()
            if "/ticker/bookTicker" in url:
                return 200, {}, json.dumps({
                    "symbol": "BTCUSDT", "bidPrice": "95100.0", "bidQty": "1.5",
                    "askPrice": "95101.0", "askQty": "2.0",
                }).encode()
            if "/klines" in url:
                t1 = int((self.now - timedelta(hours=2)).timestamp() * 1000)
                t2 = int((self.now - timedelta(hours=1)).timestamp() * 1000)
                return 200, {}, json.dumps([
                    [t1, "94000", "95000", "93500", "94800", "100", t1 + 3600000],
                    [t2, "94800", "95500", "94700", "95100", "120", t2 + 3600000],
                ]).encode()
            if "/trades" in url:
                return 200, {}, json.dumps([
                    {"id": 1, "price": "95100.5", "qty": "0.1", "time": self.event_ms, "isBuyerMaker": False},
                ]).encode()
            if "/depth" in url:
                return 200, {}, json.dumps({
                    "lastUpdateId": 42, "bids": [["95100.0", "1.0"]], "asks": [["95101.0", "1.0"]],
                }).encode()
            if "/exchangeInfo" in url:
                return 200, {}, json.dumps({
                    "serverTime": self.event_ms,
                    "symbols": [{"symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC", "quoteAsset": "USDT"}],
                }).encode()
            return 404, {}, b"{}"

        adapter = self._adapter(_responder)
        unattested = adapter.fetch_ticker("BTCUSDT", market_type="spot", attested_sources=(), now=self.now)
        self.assertEqual(unattested["status"], DataStatus.HISTORICAL.value)
        self.assertEqual(unattested["canonical_instrument_id"], "binance:spot:BTCUSDT")
        self.assertEqual(len(unattested["source_payload_fingerprint"]), 64)
        self.assertFalse(unattested["broker_execution"])

        self.limiter.clear_cache()
        live = adapter.fetch_ticker("BTCUSDT", market_type="spot", attested_sources=(SPOT_PROVIDER_NAME,), now=self.now)
        self.assertEqual(live["status"], DataStatus.LIVE.value)

        bbo = adapter.fetch_book_ticker("BTCUSDT", market_type="spot", now=self.now)
        self.assertEqual(bbo["data"]["spread"], 1.0)

        klines = adapter.fetch_klines("BTCUSDT", market_type="spot", interval="1h", now=self.now)
        self.assertEqual(len(klines["data"]["bars"]), 2)

        trades = adapter.fetch_recent_trades("BTCUSDT", market_type="spot", now=self.now)
        self.assertEqual(trades["data"]["trades"][0]["side"], "buy")

        depth = adapter.fetch_order_book("BTCUSDT", market_type="spot", now=self.now)
        self.assertEqual(depth["data"]["last_update_id"], 42)

        meta = adapter.fetch_exchange_metadata("BTCUSDT", market_type="spot", now=self.now)
        self.assertEqual(meta["data"]["base_asset"], "BTC")

    def test_futures_mark_index_funding_open_interest_and_historical_stats(self):
        def _responder(url, headers, timeout):
            if "/premiumIndex" in url:
                return 200, {}, json.dumps({
                    "symbol": "BTCUSDT", "markPrice": "95120.0", "indexPrice": "95100.0",
                    "lastFundingRate": "0.0001", "nextFundingTime": self.event_ms + 3600000, "time": self.event_ms,
                }).encode()
            if "/openInterestHist" in url:
                return 200, {}, json.dumps([
                    {"symbol": "BTCUSDT", "sumOpenInterest": "50000", "sumOpenInterestValue": "4750000000", "timestamp": self.event_ms - 3600000},
                ]).encode()
            if "/openInterest" in url:
                return 200, {}, json.dumps({
                    "symbol": "BTCUSDT", "openInterest": "51234.5", "time": self.event_ms,
                }).encode()
            return 404, {}, b"{}"

        adapter = self._adapter(_responder)
        mark = adapter.fetch_futures_mark_and_funding("BTCUSDT", attested_sources=(FUTURES_PROVIDER_NAME,), now=self.now)
        self.assertEqual(mark["status"], DataStatus.LIVE.value)
        self.assertEqual(mark["canonical_instrument_id"], "binance:usdm_perp:BTCUSDT")
        self.assertEqual(mark["data"]["basis"], 20.0)
        self.assertEqual(mark["data"]["last_funding_rate"], 0.0001)

        oi = adapter.fetch_futures_open_interest("BTCUSDT", now=self.now)
        self.assertEqual(oi["data"]["open_interest"], 51234.5)

        hist = adapter.fetch_futures_historical_stats("BTCUSDT", period="1h", now=self.now)
        self.assertEqual(len(hist["data"]["open_interest_history"]), 1)

    def test_rejects_crossed_bbo_nonfinite_prices_stale_future_and_bad_klines(self):
        # Crossed BBO
        adapter = self._adapter(lambda u, h, t: (200, {}, json.dumps({
            "symbol": "BTCUSDT", "bidPrice": "105.0", "bidQty": "1", "askPrice": "104.0", "askQty": "1",
        }).encode()))
        bbo = adapter.fetch_book_ticker("BTCUSDT", now=self.now)
        self.assertEqual(bbo["status"], DataStatus.UNAVAILABLE.value)
        self.assertIn("Crossed", bbo["reason"])

        # Non-finite price
        self.limiter.clear_cache()
        adapter = self._adapter(lambda u, h, t: (200, {}, json.dumps({
            "symbol": "BTCUSDT", "lastPrice": "NaN", "closeTime": self.event_ms,
        }).encode()))
        bad_p = adapter.fetch_ticker("BTCUSDT", now=self.now)
        self.assertEqual(bad_p["status"], DataStatus.UNAVAILABLE.value)

        # Stale & future timestamps
        for delta_s in (-600, 120):
            self.limiter.clear_cache()
            ts_ms = int((self.now + timedelta(seconds=delta_s)).timestamp() * 1000)
            adapter = self._adapter(lambda u, h, t, m=ts_ms: (200, {}, json.dumps({
                "symbol": "BTCUSDT", "lastPrice": "95000", "closeTime": m,
            }).encode()))
            res = adapter.fetch_ticker("BTCUSDT", now=self.now)
            self.assertEqual(res["status"], DataStatus.UNAVAILABLE.value)

        # Duplicate and out-of-order klines
        t1 = int((self.now - timedelta(hours=2)).timestamp() * 1000)
        t2 = int((self.now - timedelta(hours=1)).timestamp() * 1000)
        for bad_rows, word in [
            ([[t1, "1", "2", "1", "2", "1", t1 + 1], [t1, "1", "2", "1", "2", "1", t1 + 1]], "Duplicate"),
            ([[t2, "1", "2", "1", "2", "1", t2 + 1], [t1, "1", "2", "1", "2", "1", t1 + 1]], "Out-of-order"),
        ]:
            self.limiter.clear_cache()
            adapter = self._adapter(lambda u, h, t, r=bad_rows: (200, {}, json.dumps(r).encode()))
            res = adapter.fetch_klines("BTCUSDT", now=self.now)
            self.assertEqual(res["status"], DataStatus.UNAVAILABLE.value)
            self.assertIn(word, res["reason"])

    def test_rate_limit_429_and_provider_outage_503_return_unavailable(self):
        for status_code in (429, 503):
            self.limiter.clear_cache()
            adapter = self._adapter(lambda u, h, t, sc=status_code: (sc, {"retry-after": "1"}, b""))
            res = adapter.fetch_ticker("BTCUSDT", now=self.now)
            self.assertEqual(res["status"], DataStatus.UNAVAILABLE.value)
            self.assertIn(str(status_code), res["reason"])

    def test_manifest_and_coingecko_separation(self):
        manifest = adapter_manifest()
        self.assertIn("crypto_aggregated", ADAPTERS)
        self.assertIn("binance_extended", manifest)
        caps = binance_market_capabilities()
        self.assertTrue(caps["separate_from_coingecko"])
        self.assertFalse(caps["signed_endpoints_supported"])
        self.assertFalse(caps["broker_execution"])


if __name__ == "__main__":
    unittest.main()
