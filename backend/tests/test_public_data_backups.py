"""Tests for the verified public backup data sources (offline, fixture-backed)."""
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

os.environ.setdefault("MARKET_MIND_DB", tempfile.mkdtemp() + "/backups.db")

from fastapi.testclient import TestClient
from app import four_market_bars
from app.four_market_bars import IngestionError, ingest_bars
from app.market_data import DataStatus, MarketDataBatch, OHLCVBar
from app.provider_adapters import ProviderError
from app.public_data_backups import (
    BACKUP_SOURCES,
    binance_aggtrades,
    backup_manifest,
    binance_klines_bars,
    frankfurter_bars,
    probe_backup_sources,
    yahoo_futures_quote,
)

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _batch(symbol, source):
    return MarketDataBatch(
        symbol=symbol, interval="1d", status=DataStatus.HISTORICAL,
        source=source, retrieved_at=NOW,
        bars=[OHLCVBar(timestamp=NOW, open=100, high=110, low=90, close=105, volume=5)],
    )


BINANCE_ROWS = [
    [1796342400000, "100.0", "110.0", "90.0", "105.0", "1234.5",
     1796428799999, "0", 10, "0", "0", "0"],
    [1796428800000, "105.0", "115.0", "100.0", "112.0", "2345.5",
     1796515199999, "0", 10, "0", "0", "0"],
]


class ManifestTests(unittest.TestCase):
    def test_manifest_covers_every_market_group_and_is_keyless(self):
        manifest = backup_manifest()
        self.assertEqual(manifest["count"], len(BACKUP_SOURCES))
        self.assertTrue(manifest["all_keyless"])
        categories = set(manifest["categories"])
        for expected in ("forex", "crypto", "commodities", "equities", "macro", "news"):
            self.assertIn(expected, categories)
        self.assertIn("never filled", manifest["note"])


class BinanceTests(unittest.TestCase):
    def test_klines_parse_to_valid_bars_with_provider_volume(self):
        with patch("app.public_data_backups._get_json", return_value=BINANCE_ROWS):
            batch = binance_klines_bars("BTCUSD", "1d", 10)
        self.assertEqual(batch.source, "binance-public")
        self.assertEqual(batch.status, DataStatus.HISTORICAL)
        self.assertEqual(len(batch.bars), 2)
        self.assertEqual(batch.bars[-1].close, 112.0)
        self.assertEqual(batch.bars[-1].volume, 2345.5)
        self.assertTrue(any("USDT" in warning for warning in batch.warnings))

    def test_unmapped_symbol_is_rejected(self):
        with self.assertRaises(ProviderError):
            binance_klines_bars("DOGEUSD")

    def test_empty_payload_is_rejected(self):
        with patch("app.public_data_backups._get_json", return_value=[]):
            with self.assertRaises(ProviderError):
                binance_klines_bars("BTCUSD")

    def test_aggtrades_parse_sign_dedupe_and_provenance(self):
        rows = [
            {"a": 2, "p": "101.0", "q": "2.0", "f": 1, "l": 1, "T": 1796428801000, "m": True},
            {"a": 1, "p": "100.0", "q": "1.0", "f": 1, "l": 1, "T": 1796428800000, "m": False},
            {"a": 2, "p": "101.0", "q": "2.0", "f": 1, "l": 1, "T": 1796428801000, "m": True},
            {"a": 3, "p": "bad", "q": "1.0", "T": 1796428802000, "m": False},
            {"a": 4, "p": "102.0", "q": "1.0", "T": 1796428803000, "m": "yes"},
        ]
        with patch("app.public_data_backups._get_json", return_value=rows) as fetch:
            trades, prov = binance_aggtrades("BTCUSD", limit=1000)
        self.assertIn("aggTrades", fetch.call_args.args[1])
        self.assertEqual(prov["provider"], "binance-public")
        self.assertEqual(prov["symbol"], "BTCUSDT")
        self.assertEqual(prov["trade_count"], 2)
        self.assertEqual(prov["data_status"], "HISTORICAL")
        self.assertEqual([t.signed_quantity for t in trades], [1.0, -2.0])
        self.assertLess(trades[0].timestamp, trades[1].timestamp)

    def test_aggtrades_bounds_and_unmapped_symbol(self):
        with self.assertRaises(ProviderError):
            binance_aggtrades("DOGEUSD")
        with self.assertRaises(ValueError):
            binance_aggtrades("BTCUSDT", limit=1001)
        with self.assertRaises(ValueError):
            binance_aggtrades("BTCUSDT", from_id=-1)
        with patch("app.public_data_backups._get_json", return_value=[]):
            with self.assertRaises(ProviderError):
                binance_aggtrades("BTCUSDT")
        with patch("app.public_data_backups._get_json", return_value=[
            {"a": 42, "p": "100.0", "q": "1.0", "T": 1796428800000, "m": False},
        ]) as fetch:
            binance_aggtrades("BTCUSDT", limit=10, from_id=42)
        self.assertIn("fromId=42", fetch.call_args.args[1])


class FrankfurterTests(unittest.TestCase):
    def test_history_parses_to_single_fixing_bars(self):
        payload = {
            "amount": 1.0, "base": "EUR",
            "rates": {
                "2026-12-01": {"USD": 1.09},
                "2026-12-02": {"USD": 1.10},
            },
        }
        with patch("app.public_data_backups._get_json", return_value=payload):
            batch = frankfurter_bars("EURUSD", "1d", 10)
        self.assertEqual(batch.source, "frankfurter-public")
        self.assertEqual(len(batch.bars), 2)
        bar = batch.bars[0]
        self.assertEqual((bar.open, bar.high, bar.low, bar.close), (1.09, 1.09, 1.09, 1.09))
        self.assertTrue(any("single published fixing" in w for w in batch.warnings))

    def test_invalid_pair_and_intraday_are_rejected(self):
        with self.assertRaises(ProviderError):
            frankfurter_bars("EUR")
        with self.assertRaises(ValueError):
            frankfurter_bars("EURUSD", "1h")


class FallbackIntegrationTests(unittest.TestCase):
    def test_crypto_uses_binance_when_coingecko_fails(self):
        with patch("app.four_market_bars._coingecko_bars",
                   side_effect=ProviderError("coingecko-public returned HTTP 429")), \
             patch("app.public_data_backups.binance_klines_bars",
                   return_value=_batch("BTCUSD", "binance-public")), \
             patch("app.four_market_bars.market_store.store_batch", return_value={}):
            result = ingest_bars("BTCUSD", "crypto", "1d", store=False, allow_fallback=True)
        self.assertEqual(result["source"], "binance-public")
        self.assertTrue(any("Binance backup" in w for w in result["warnings"]))

    def test_forex_uses_frankfurter_when_ecb_fails(self):
        with patch("app.four_market_bars._ecb_bars",
                   side_effect=ProviderError("ECB timeout")), \
             patch("app.public_data_backups.frankfurter_bars",
                   return_value=_batch("EURUSD", "frankfurter-public")), \
             patch("app.four_market_bars.market_store.store_batch", return_value={}):
            result = ingest_bars("EURUSD", "forex", "1d", store=False, allow_fallback=True)
        self.assertEqual(result["source"], "frankfurter-public")
        self.assertTrue(any("Frankfurter backup" in w for w in result["warnings"]))

    def test_default_still_surfaces_primary_failure(self):
        with patch("app.four_market_bars._coingecko_bars",
                   side_effect=ProviderError("coingecko-public returned HTTP 429")):
            with self.assertRaises(ProviderError):
                ingest_bars("BTCUSD", "crypto", "1d", store=False)

    def test_both_sources_failing_is_explicit(self):
        with patch("app.four_market_bars._coingecko_bars",
                   side_effect=ProviderError("coingecko down")), \
             patch("app.public_data_backups.binance_klines_bars",
                   side_effect=ProviderError("binance down")), \
             patch("app.four_market_bars.market_store.store_batch", return_value={}):
            with self.assertRaises(IngestionError) as ctx:
                ingest_bars("BTCUSD", "crypto", "1d", store=False, allow_fallback=True)
        self.assertIn("Binance backup also failed", str(ctx.exception))

    def test_forex_intraday_is_not_silently_fallen_back(self):
        with patch("app.four_market_bars.market_store.store_batch", return_value={}):
            with self.assertRaises(IngestionError):
                ingest_bars("EURUSD", "forex", "1h", store=False, allow_fallback=True)


class FuturesBackupTests(unittest.TestCase):
    META = {"chart": {"result": [{"meta": {
        "symbol": "GC=F", "instrumentType": "FUTURE",
        "regularMarketPrice": 3783.3, "regularMarketTime": 1796421598,
        "currency": "USD", "exchangeName": "CMX", "fullExchangeName": "COMEX",
        "shortName": "Gold Feb 27", "exchangeTimezoneName": "America/New_York",
    }}]}}

    def test_futures_quote_is_tagged_and_keeps_no_invented_bid_ask(self):
        with patch("app.public_data_backups._get_json", return_value=self.META):
            quote = yahoo_futures_quote("GC=F")
        self.assertEqual(quote.status, DataStatus.HISTORICAL)
        self.assertEqual(quote.source, "yahoo-futures")
        self.assertEqual(quote.last, 3783.3)
        self.assertIsNone(quote.bid)
        self.assertIsNone(quote.ask)
        self.assertEqual(quote.exchange_timezone, "America/New_York")
        self.assertIn("not spot gold", quote.benchmark)
        self.assertEqual(quote.timestamp.year, 2026)

    def test_spot_symbol_is_not_silently_mapped_to_a_future(self):
        quote = yahoo_futures_quote("XAUUSD")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIn("not interchangeable", quote.reason)

    def test_non_future_instrument_is_rejected(self):
        payload = {"chart": {"result": [{"meta": {
            "symbol": "GC=F", "instrumentType": "EQUITY",
            "regularMarketPrice": 1.0, "regularMarketTime": 1796421598,
        }}]}}
        with patch("app.public_data_backups._get_json", return_value=payload):
            quote = yahoo_futures_quote("GC=F")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIn("not a listed future", quote.reason)

    def test_futures_route(self):
        from app.main import app

        with patch("app.public_data_backups._get_json", return_value=self.META):
            response = TestClient(app).get(
                "/api/intelligence/backup/commodities", params={"symbol": "GC=F"}
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["source"], "yahoo-futures")
        self.assertIn("not spot gold", body["benchmark"])


class ProbeTests(unittest.TestCase):
    def test_probe_reports_counts_without_raising(self):
        def fake(source, timeout):
            return {"name": source.name, "category": source.category,
                    "status": "reachable", "http_status": 200}

        with patch("app.public_data_backups._probe_one", side_effect=fake):
            row = probe_backup_sources(timeout=1)
        self.assertEqual(row["reachable"], len(BACKUP_SOURCES))
        self.assertEqual(row["unavailable"], 0)
        self.assertEqual(row["count"], len(BACKUP_SOURCES))

    def test_probe_rejects_unbounded_inputs(self):
        with self.assertRaises(ValueError):
            probe_backup_sources(timeout=0)
        with self.assertRaises(ValueError):
            probe_backup_sources(max_workers=99)


class ApiTests(unittest.TestCase):
    def setUp(self):
        from app.main import app

        self.client = TestClient(app)

    def test_manifest_endpoint(self):
        response = self.client.get("/api/intelligence/backup-sources")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["all_keyless"])
        self.assertIn("crypto", body["categories"])

    def test_probe_endpoint_is_bounded(self):
        with patch("app.public_data_backups.probe_backup_sources",
                   return_value={"count": 0, "reachable": 0, "unavailable": 0,
                                 "results": []}):
            response = self.client.get("/api/intelligence/backup-sources/probe")
        self.assertEqual(response.status_code, 200)


class SharedLimitedJsonTests(unittest.TestCase):
    """Characterization tests for the limited-JSON fetch seam.

    macro_backups._get_json and public_data_backups._get_json must behave
    identically (parsed payload, limiter routing, ProviderError taxonomy,
    Retry-After surfacing) so the shared helper can replace both bodies
    without behaviour change. Transport and limiter are mocked; no
    network or pacing is involved.
    """

    def _run(self, module_get_json, urlopen_side_effect):
        def passthrough(provider, key, fn):
            return fn()

        # Both seams delegate to public_data_backups.fetch_limited_json,
        # whose transport is http_guard.open_no_redirect (redirects blocked);
        # patch that seam, not urllib.request.urlopen (no longer called).
        with patch("app.public_data_backups.open_no_redirect", side_effect=urlopen_side_effect), \
                patch("app.provider_policy.LIMITER.call", side_effect=passthrough):
            return module_get_json("unit-test-provider", "https://example.invalid/data")

    def test_both_seams_parse_the_same_payload(self):
        import app.macro_backups as macro
        import app.public_data_backups as public

        class _Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _n):
                return b'{"value": 42}'

        for get_json in (public._get_json, macro._get_json):
            result = self._run(get_json, lambda req, timeout=None: _Response())
            self.assertEqual(result, {"value": 42})

    def test_both_seams_surface_retry_after_as_provider_error(self):
        import email.message
        import urllib.error

        import app.macro_backups as macro
        import app.public_data_backups as public

        headers = email.message.Message()
        headers["Retry-After"] = "60"
        error = urllib.error.HTTPError(
            "https://example.invalid/data", 429, "Too Many Requests", headers, None,
        )

        def failing_urlopen(req, timeout=None):
            raise error

        for get_json in (public._get_json, macro._get_json):
            with self.assertRaises(ProviderError) as caught:
                self._run(get_json, failing_urlopen)
            self.assertIn("429", str(caught.exception))
            self.assertIn("Retry-After: 60", str(caught.exception))

    def test_both_seams_reject_invalid_json_as_provider_error(self):
        import app.macro_backups as macro
        import app.public_data_backups as public

        class _Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _n):
                return b"not-json"

        for get_json in (public._get_json, macro._get_json):
            with self.assertRaises(ProviderError):
                self._run(get_json, lambda req, timeout=None: _Response())


if __name__ == "__main__":
    unittest.main()
