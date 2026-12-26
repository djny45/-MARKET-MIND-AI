"""Tests for the multi-market provider adapters.

Network is never touched: each adapter's single HTTP seam is patched. The
assertions focus on the safety properties that matter for a research terminal:
attribution, timestamps, honest status labels and the no-fabricated-price rule.
"""
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.market_data import DataStatus
from app.market_quotes import MarketQuote
from app.provider_adapters import (
    BinanceCryptoAdapter,
    ADAPTERS,
    CoinGeckoCryptoAdapter,
    CommoditiesAdapter,
    EcbForexAdapter,
    IndiaEquitiesAdapter,
    ProviderError,
    UsEquitiesAdapter,
    adapter_manifest,
    adapters_for,
    quotes_for_instruments,
)


def _yahoo_payload(closes, stamps=None):
    stamps = stamps or [
        int(datetime(2026, 11, 20, tzinfo=timezone.utc).timestamp()) + i * 86400
        for i in range(len(closes))
    ]
    return {
        "chart": {
            "error": None,
            "result": [{
                "timestamp": stamps,
                "meta": {"exchangeTimezoneName": "America/New_York", "currency": "USD"},
                "indicators": {"quote": [{
                    "open": list(closes), "high": list(closes),
                    "low": list(closes), "close": list(closes),
                    "volume": [1000] * len(closes),
                }]},
            }],
        },
    }


ECB_CSV = """KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE
EXR,D,USD,EUR,SP00,A,2026-11-24,1.05
EXR,D,USD,EUR,SP00,A,2026-11-25,1.10
"""


class AdapterManifestTests(unittest.TestCase):
    def test_one_primary_adapter_per_market_group(self):
        manifest = adapter_manifest()
        self.assertEqual(manifest["market_groups"], ["us", "india", "forex", "crypto", "commodities"])
        groups = [item["market_group"] for item in manifest["adapters"]]
        # Every canonical group is represented, and each entry is unique. Crypto
        # additionally exposes the explicit aggregated CoinGecko provider.
        for group in manifest["market_groups"]:
            self.assertIn(group, groups)
        pairs = [(item["market_group"], item["name"]) for item in manifest["adapters"]]
        self.assertEqual(len(pairs), len(set(pairs)))
        self.assertEqual(sorted(set(groups) - set(manifest["market_groups"])), [])

    def test_manifest_declares_server_side_credentials_and_attestation(self):
        manifest = adapter_manifest()
        self.assertTrue(manifest["credentials_required"])
        self.assertFalse(manifest["credentials_exposed"])
        self.assertTrue(manifest["live_claims_require_attestation"])
        credentials = {
            item["market_group"]: item["credentials_required"]
            for item in manifest["adapters"]
        }
        self.assertTrue(credentials["commodities"])
        self.assertFalse(credentials["crypto"])
        self.assertFalse(credentials["forex"])
        self.assertFalse(credentials["india"])
        self.assertFalse(credentials["us"])

    def test_unknown_market_group_is_rejected(self):
        with self.assertRaises(ValueError):
            adapters_for("mars")


class CommoditiesAdapterTests(unittest.TestCase):
    def test_missing_backend_key_returns_unavailable_without_network(self):
        adapter = CommoditiesAdapter()
        with patch.dict("os.environ", {}, clear=True), patch.object(
            adapter, "_raw_get", side_effect=AssertionError("transport must not run without a key")
        ):
            quote = adapter.fetch_quote(symbol="XAUUSD", name="Gold Spot")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("SIFTING_API_KEY", quote.reason)

    def test_live_quote_uses_midpoint_and_preserves_event_time(self):
        adapter = CommoditiesAdapter()
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        payload = {"s": "XAUUSD", "b": "2387.42", "a": "2387.62", "t": now_ms}
        with patch.dict("os.environ", {"SIFTING_API_KEY": "test-secret"}), \
             patch.object(adapter, "_get_json", return_value=payload) as get_json:
            quote = adapter.fetch_quote(
                symbol="XAUUSD", name="Gold Spot",
                attested_sources=("siftingio-commodities",),
            )
        self.assertEqual(quote.status, DataStatus.LIVE)
        self.assertEqual(quote.last, 2387.52)
        self.assertEqual(quote.bid, 2387.42)
        self.assertEqual(quote.ask, 2387.62)
        self.assertEqual(quote.source, "siftingio-commodities")
        self.assertEqual(int(quote.timestamp.timestamp() * 1000), now_ms)
        self.assertIn("/commodities/XAUUSD", get_json.call_args.args[0])

    def test_unattested_provider_is_not_labelled_live(self):
        adapter = CommoditiesAdapter()
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        with patch.dict("os.environ", {"SIFTING_API_KEY": "test-secret"}), \
             patch.object(adapter, "_get_json", return_value={
                 "s": "XAGUSD", "b": "30.1", "a": "30.2", "t": now_ms,
             }):
            quote = adapter.fetch_quote(symbol="XAGUSD", name="Silver Spot")
        self.assertEqual(quote.status, DataStatus.HISTORICAL)

    def test_wti_and_brent_reference_aliases_map_to_provider_symbols(self):
        adapter = CommoditiesAdapter()
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        with patch.dict("os.environ", {"SIFTING_API_KEY": "test-secret"}), \
             patch.object(adapter, "_get_json", return_value={
                 "s": "WTIUSD", "b": "70.0", "a": "70.2", "t": now_ms,
             }) as get_json:
            quote = adapter.fetch_quote(
                symbol="WTI", name="WTI reference",
                attested_sources=("siftingio-commodities",),
            )
        self.assertEqual(quote.status, DataStatus.LIVE)
        self.assertIn("/commodities/WTIUSD", get_json.call_args.args[0])
        self.assertEqual(quote.exchange, "SiftingIO reference")

    def test_brent_reference_alias_maps_to_provider_symbol(self):
        adapter = CommoditiesAdapter()
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        with patch.dict("os.environ", {"SIFTING_API_KEY": "test-secret"}), \
             patch.object(adapter, "_get_json", return_value={
                 "s": "UKOUSD", "b": "74.0", "a": "74.2", "t": now_ms,
             }) as get_json:
            quote = adapter.fetch_quote(
                symbol="BRENT", name="Brent reference",
                attested_sources=("siftingio-commodities",),
            )
        self.assertEqual(quote.status, DataStatus.LIVE)
        self.assertIn("/commodities/UKOUSD", get_json.call_args.args[0])
        self.assertEqual(quote.exchange, "SiftingIO reference")

    def test_mcx_contracts_remain_unavailable_without_exact_contract_mapping(self):
        adapter = CommoditiesAdapter()
        for symbol in ("MCXGOLD", "MCXSILVER", "MCXCRUDE"):
            with self.subTest(symbol=symbol), patch.object(
                adapter, "_get_json", side_effect=AssertionError("unsupported contracts must not be fetched")
            ):
                quote = adapter.fetch_quote(symbol=symbol, name=symbol, exchange="MCX", currency="INR")
                self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
                self.assertIsNone(quote.last)
                self.assertIn("MCX", quote.reason)

    def test_crossed_or_missing_quote_is_unavailable(self):
        adapter = CommoditiesAdapter()
        with patch.dict("os.environ", {"SIFTING_API_KEY": "test-secret"}), \
             patch.object(adapter, "_get_json", return_value={
                 "s": "XAUUSD", "b": "2400", "a": "2399", "t": 1790000000000,
             }):
            quote = adapter.fetch_quote(symbol="XAUUSD", name="Gold Spot")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("crossed", quote.reason)

    def test_provider_symbol_mismatch_is_unavailable(self):
        adapter = CommoditiesAdapter()
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        with patch.dict("os.environ", {"SIFTING_API_KEY": "test-secret"}), \
             patch.object(adapter, "_get_json", return_value={
                 "s": "XAGUSD", "b": "2387.42", "a": "2387.62", "t": now_ms,
             }):
            quote = adapter.fetch_quote(symbol="XAUUSD", name="Gold Spot")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("symbol mismatch", quote.reason)

    def test_stale_commodity_quote_is_unavailable(self):
        adapter = CommoditiesAdapter()
        old_ms = int((datetime.now(timezone.utc) - timedelta(minutes=3)).timestamp() * 1000)
        with patch.dict("os.environ", {"SIFTING_API_KEY": "test-secret"}), \
             patch.object(adapter, "_get_json", return_value={
                 "s": "XAUUSD", "b": "2387.42", "a": "2387.62", "t": old_ms,
             }):
            quote = adapter.fetch_quote(symbol="XAUUSD", name="Gold Spot")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("stale", quote.reason)

    def test_future_commodity_timestamp_is_unavailable(self):
        adapter = CommoditiesAdapter()
        future_ms = int((datetime.now(timezone.utc) + timedelta(minutes=3)).timestamp() * 1000)
        with patch.dict("os.environ", {"SIFTING_API_KEY": "test-secret"}), \
             patch.object(adapter, "_get_json", return_value={
                 "s": "XAUUSD", "b": "2387.42", "a": "2387.62", "t": future_ms,
             }):
            quote = adapter.fetch_quote(symbol="XAUUSD", name="Gold Spot")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("future", quote.reason)


class StatusResolutionTests(unittest.TestCase):
    def test_unattested_source_degrades_to_historical(self):
        adapter = UsEquitiesAdapter()
        self.assertEqual(
            adapter.resolve_status([]), DataStatus.HISTORICAL
        )

    def test_attested_source_may_claim_preferred_status(self):
        # CoinGecko remains the delayed/attested adapter; Yahoo chart closes are
        # deliberately historical-only and are covered separately below.
        adapter = CoinGeckoCryptoAdapter()
        self.assertEqual(
            adapter.resolve_status(["coingecko-public"]), DataStatus.DELAYED
        )

    def test_attestation_is_case_insensitive_and_exact(self):
        adapter = CoinGeckoCryptoAdapter()
        self.assertEqual(
            adapter.resolve_status(["  CoinGecko-Public "]), DataStatus.DELAYED
        )
        # A near-miss must not grant the label.
        self.assertEqual(
            adapter.resolve_status(["coingecko"]), DataStatus.HISTORICAL
        )
        # Yahoo chart closes never rise above HISTORICAL even when attested.
        self.assertEqual(
            UsEquitiesAdapter().resolve_status(["yahoo-us-equities"]), DataStatus.HISTORICAL
        )

    def test_adapter_without_attestation_requirement_keeps_its_label(self):
        adapter = EcbForexAdapter()
        self.assertEqual(
            adapter.resolve_status([]), DataStatus.HISTORICAL
        )


class UsEquitiesAdapterTests(unittest.TestCase):
    def test_maps_us_symbols_to_provider_conventions(self):
        adapter = UsEquitiesAdapter()
        self.assertEqual(adapter.provider_symbol("AAPL"), "AAPL")
        self.assertEqual(adapter.provider_symbol("spx"), "^GSPC")

    def test_successful_fetch_is_labelled_historical_without_attestation(self):
        adapter = UsEquitiesAdapter()
        with patch.object(adapter, "_get_json", return_value=_yahoo_payload([100.0, 103.0])):
            quote = adapter.fetch_quote(symbol="AAPL", name="Apple Inc.")
        self.assertIsInstance(quote, MarketQuote)
        self.assertEqual(quote.status, DataStatus.HISTORICAL)
        self.assertEqual(quote.status_label, "HISTORICAL")
        self.assertEqual(quote.last, 103.0)
        self.assertEqual(quote.source, "yahoo-us-equities")
        self.assertEqual(quote.market_group, "us")
        self.assertEqual(quote.change_pct, 3.0)
        self.assertEqual(quote.timestamp.tzinfo, timezone.utc)
        self.assertGreaterEqual(quote.retrieved_at, quote.timestamp)

    def test_yahoo_chart_close_remains_historical_even_with_attestation(self):
        adapter = UsEquitiesAdapter()
        with patch.object(adapter, "_get_json", return_value=_yahoo_payload([100.0, 103.0])):
            quote = adapter.fetch_quote(
                symbol="AAPL", name="Apple Inc.",
                attested_sources=["yahoo-us-equities"],
            )
        self.assertEqual(quote.status, DataStatus.HISTORICAL)
        self.assertEqual(quote.quote_type, "close")

    def test_transport_failure_returns_unavailable_not_a_price(self):
        adapter = UsEquitiesAdapter()
        with patch.object(adapter, "_get_json", side_effect=ProviderError("upstream 503")):
            quote = adapter.fetch_quote(symbol="AAPL", name="Apple Inc.")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("503", quote.reason)
        self.assertEqual(quote.source, "yahoo-us-equities")

    def test_empty_close_series_returns_unavailable(self):
        adapter = UsEquitiesAdapter()
        payload = {"chart": {"error": None, "result": [{
            "timestamp": [], "indicators": {"quote": [{"close": []}]}}]}}
        with patch.object(adapter, "_get_json", return_value=payload):
            quote = adapter.fetch_quote(symbol="AAPL", name="Apple Inc.")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)

    def test_non_finite_and_negative_closes_are_skipped(self):
        adapter = UsEquitiesAdapter()
        payload = _yahoo_payload([100.0, float("nan"), -5.0, 104.0])
        with patch.object(adapter, "_get_json", return_value=payload):
            quote = adapter.fetch_quote(symbol="AAPL", name="Apple Inc.")
        self.assertEqual(quote.last, 104.0)

    def test_malformed_stamps_and_bool_values_fail_closed(self):
        adapter = UsEquitiesAdapter()
        bad_stamp = _yahoo_payload([100.0], stamps=["abc"])
        with patch.object(adapter, "_get_json", return_value=bad_stamp):
            quote = adapter.fetch_quote(symbol="AAPL", name="Apple Inc.")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        huge_stamp = _yahoo_payload([100.0], stamps=[1e30])
        with patch.object(adapter, "_get_json", return_value=huge_stamp):
            quote = adapter.fetch_quote(symbol="AAPL", name="Apple Inc.")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        bool_close = _yahoo_payload([True])
        with patch.object(adapter, "_get_json", return_value=bool_close):
            quote = adapter.fetch_quote(symbol="AAPL", name="Apple Inc.")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(adapter._finite(True))
        self.assertEqual(adapter._finite("100.5"), 100.5)
        # Valid pairs survive alongside malformed rows.
        mixed = _yahoo_payload([100.0, 101.0], stamps=["abc", 1796342400])
        with patch.object(adapter, "_get_json", return_value=mixed):
            quote = adapter.fetch_quote(symbol="AAPL", name="Apple Inc.")
        self.assertEqual(quote.last, 101.0)


    def test_yahoo_daily_adapter_manifest_does_not_claim_delay(self):
        capability = UsEquitiesAdapter.capability
        self.assertEqual(capability.preferred_status, DataStatus.HISTORICAL)
        self.assertFalse(capability.requires_attestation)

class IndiaEquitiesAdapterTests(unittest.TestCase):
    def test_suffixes_nse_and_bse_symbols(self):
        adapter = IndiaEquitiesAdapter()
        self.assertEqual(adapter.provider_symbol("RELIANCE", "NSE"), "RELIANCE.NS")
        self.assertEqual(adapter.provider_symbol("RELIANCE", "BSE"), "RELIANCE.BO")
        self.assertEqual(adapter.provider_symbol("NIFTY50"), "^NSEI")
        self.assertEqual(adapter.provider_symbol("SENSEX"), "^BSESN")

    def test_india_quote_keeps_inr_and_nse_exchange(self):
        adapter = IndiaEquitiesAdapter()
        with patch.object(adapter, "_get_json", return_value=_yahoo_payload([1400.0, 1450.5])):
            quote = adapter.fetch_quote(
                symbol="RELIANCE", name="Reliance Industries Ltd.",
                exchange="NSE", currency="INR",
            )
        self.assertEqual(quote.market_group, "india")
        self.assertEqual(quote.currency, "INR")
        self.assertEqual(quote.exchange, "NSE")
        self.assertEqual(quote.last, 1450.5)
        self.assertEqual(quote.status, DataStatus.HISTORICAL)

    def test_yahoo_india_chart_close_stays_historical_even_with_attestation(self):
        adapter = IndiaEquitiesAdapter()
        with patch.object(adapter, "_get_json", return_value=_yahoo_payload([1400.0, 1450.5])):
            quote = adapter.fetch_quote(
                symbol="RELIANCE", name="Reliance Industries Ltd.",
                exchange="NSE", currency="INR",
                attested_sources=["yahoo-india-nse-bse"],
            )
        self.assertEqual(quote.status, DataStatus.HISTORICAL)
        self.assertEqual(quote.quote_type, "close")

    def test_india_failure_is_unavailable_with_reason(self):
        adapter = IndiaEquitiesAdapter()
        with patch.object(adapter, "_get_json", side_effect=ProviderError("HTTP 404")):
            quote = adapter.fetch_quote(symbol="RELIANCE", name="Reliance Industries Ltd.")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertEqual(quote.market_group, "india")


class EcbForexAdapterTests(unittest.TestCase):
    def test_direct_pair_uses_ecb_rate_and_reference_date(self):
        adapter = EcbForexAdapter()
        with patch.object(adapter, "_get", return_value=ECB_CSV):
            quote = adapter.fetch_quote(symbol="EURUSD", name="Euro / US Dollar")
        self.assertEqual(quote.last, 1.10)
        self.assertEqual(quote.quote_type, "reference")
        self.assertEqual(quote.status, DataStatus.HISTORICAL)
        self.assertEqual(quote.timestamp.date().isoformat(), "2026-11-25")
        self.assertIsNone(quote.bid)
        self.assertIsNone(quote.ask)

    def test_inverse_pair_is_reciprocal(self):
        adapter = EcbForexAdapter()
        with patch.object(adapter, "_get", return_value=ECB_CSV):
            quote = adapter.fetch_quote(symbol="USDEUR", name="US Dollar / Euro")
        self.assertAlmostEqual(quote.last, 1 / 1.10, places=6)

    def test_cross_rate_uses_eur_pivot(self):
        adapter = EcbForexAdapter()
        usd = ECB_CSV
        jpy = ECB_CSV.replace("USD", "JPY").replace("1.05", "160.0").replace("1.10", "162.0")
        with patch.object(adapter, "_get", side_effect=lambda url, accept: (
            jpy if "JPY" in url else usd
        )):
            quote = adapter.fetch_quote(symbol="USDJPY", name="US Dollar / Japanese Yen")
        self.assertAlmostEqual(quote.last, 162.0 / 1.10, places=6)

    def test_malformed_pair_is_unavailable(self):
        adapter = EcbForexAdapter()
        quote = adapter.fetch_quote(symbol="GOLD", name="Gold")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIn("currency pair", quote.reason)

    def test_ecb_transport_failure_is_unavailable(self):
        adapter = EcbForexAdapter()
        with patch.object(adapter, "_get", side_effect=ProviderError("ECB timeout")):
            quote = adapter.fetch_quote(symbol="EURUSD", name="Euro / US Dollar")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)

    def test_ecb_non_positive_rate_is_rejected(self):
        adapter = EcbForexAdapter()
        bad = ECB_CSV.replace("1.10", "0")
        with patch.object(adapter, "_get", return_value=bad):
            quote = adapter.fetch_quote(symbol="EURUSD", name="Euro / US Dollar")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)


class BinanceCryptoAdapterTests(unittest.TestCase):
    def test_symbol_aliases_explicitly_resolve_to_usdt(self):
        adapter = BinanceCryptoAdapter()
        self.assertEqual(adapter.provider_symbol("BTCUSD"), ("BTCUSDT", "USDT"))
        self.assertEqual(adapter.provider_symbol("ETHUSDT"), ("ETHUSDT", "USDT"))
        self.assertEqual(adapter.provider_symbol("SOLUSD"), ("SOLUSDT", "USDT"))
        self.assertIsNone(adapter.provider_symbol("DOGEUSD"))

    def test_successful_price_snapshot_uses_retrieval_time_and_usdt_currency(self):
        adapter = BinanceCryptoAdapter()
        payload = {"symbol": "BTCUSDT", "price": "91234.5"}
        with patch.object(adapter, "_get_json", return_value=payload):
            quote = adapter.fetch_quote(symbol="BTCUSD", name="Bitcoin / Tether")
        self.assertEqual(quote.last, 91234.5)
        self.assertEqual(quote.currency, "USDT")
        self.assertEqual(quote.symbol, "BTCUSDT")
        self.assertEqual(quote.source, "binance-public-crypto")
        self.assertEqual(quote.timestamp, quote.retrieved_at)
        self.assertEqual(quote.quote_type, "indicative")
        self.assertEqual(quote.status, DataStatus.HISTORICAL)

    def test_attestation_does_not_upgrade_untimestamped_snapshot(self):
        adapter = BinanceCryptoAdapter()
        payload = {"symbol": "BTCUSDT", "price": "100"}
        with patch.object(adapter, "_get_json", return_value=payload):
            quote = adapter.fetch_quote(
                symbol="BTCUSDT", name="Bitcoin / Tether",
                attested_sources=["binance-public-crypto"],
            )
        self.assertEqual(quote.status, DataStatus.HISTORICAL)

    def test_unmapped_symbol_is_unavailable(self):
        quote = BinanceCryptoAdapter().fetch_quote(symbol="DOGEUSD", name="Dogecoin")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)

    def test_mismatched_symbol_is_unavailable(self):
        adapter = BinanceCryptoAdapter()
        with patch.object(adapter, "_get_json", return_value={
            "symbol": "ETHUSDT", "price": "100",
        }):
            quote = adapter.fetch_quote(symbol="BTCUSD", name="Bitcoin")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("symbol mismatch", quote.reason)

    def test_missing_snapshot_price_is_unavailable(self):
        adapter = BinanceCryptoAdapter()
        with patch.object(adapter, "_get_json", return_value={"symbol": "BTCUSDT"}):
            quote = adapter.fetch_quote(symbol="BTCUSD", name="Bitcoin")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("omitted price", quote.reason)

    def test_transport_failure_is_unavailable(self):
        adapter = BinanceCryptoAdapter()
        with patch.object(adapter, "_get_json", side_effect=ProviderError("Binance timeout")):
            quote = adapter.fetch_quote(symbol="BTCUSD", name="Bitcoin")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)


class CoinGeckoAdapterTests(unittest.TestCase):
    def test_known_symbol_maps_to_coin_id(self):
        adapter = CoinGeckoCryptoAdapter()
        self.assertEqual(adapter.coin_id("BTCUSD"), "bitcoin")
        self.assertEqual(adapter.coin_id("btcusdt"), "bitcoin")
        self.assertIsNone(adapter.coin_id("DOGEUSD"))

    def test_successful_snapshot_uses_provider_timestamp(self):
        adapter = CoinGeckoCryptoAdapter()
        observed = int(datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc).timestamp())
        payload = {"bitcoin": {"usd": 95000.5, "last_updated_at": observed}}
        with patch.object(adapter, "_get_json", return_value=payload):
            quote = adapter.fetch_quote(symbol="BTCUSD", name="Bitcoin / US Dollar")
        self.assertEqual(quote.last, 95000.5)
        self.assertEqual(quote.quote_type, "mid")
        self.assertEqual(int(quote.timestamp.timestamp()), observed)
        self.assertEqual(quote.market_group, "crypto")

    def test_unmapped_symbol_is_unavailable(self):
        adapter = CoinGeckoCryptoAdapter()
        quote = adapter.fetch_quote(symbol="DOGEUSD", name="Dogecoin")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIn("asset id", quote.reason)

    def test_missing_price_is_unavailable(self):
        adapter = CoinGeckoCryptoAdapter()
        with patch.object(adapter, "_get_json", return_value={"bitcoin": {"usd": None}}):
            quote = adapter.fetch_quote(symbol="BTCUSD", name="Bitcoin / US Dollar")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)

    def test_rate_limit_is_reported_with_retry_after(self):
        """A 429 must be distinguishable from an outage in the UNAVAILABLE reason.

        Patch the raw transport, not the limiter: this test asserts the error
        message, while backoff/cooldown behaviour is tested separately in
        ``test_provider_policy`` with a fake clock.
        """
        adapter = CoinGeckoCryptoAdapter()
        from app.provider_policy import ProviderLimiter

        # Fake clock advances when "sleeping" so a cooldown deadline is reached
        # without any real wall-clock wait.
        now = [0.0]

        def advance(seconds: float) -> None:
            now[0] += max(seconds, 0.0)

        no_sleep_limiter = ProviderLimiter(clock=lambda: now[0], sleep=advance)
        with patch("app.provider_policy.LIMITER", no_sleep_limiter), \
             patch.object(adapter, "_raw_get", side_effect=ProviderError(
                "coingecko-public returned HTTP 429 (Retry-After: 60s)"
            )):
            quote = adapter.fetch_quote(symbol="BTCUSD", name="Bitcoin / US Dollar")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIn("429", quote.reason)
        self.assertIn("Retry-After: 60", quote.reason)
        self.assertIsNone(quote.last)

    def test_future_provider_timestamp_is_clamped_to_retrieval(self):
        adapter = CoinGeckoCryptoAdapter()
        future = int(datetime(2030, 1, 1, tzinfo=timezone.utc).timestamp())
        with patch.object(adapter, "_get_json",
                           return_value={"bitcoin": {"usd": 100.0, "last_updated_at": future}}):
            quote = adapter.fetch_quote(symbol="BTCUSD", name="Bitcoin / US Dollar")
        self.assertLessEqual(quote.timestamp, quote.retrieved_at)


class ExchangeTimezoneTests(unittest.TestCase):
    def test_yahoo_timezone_is_carried_into_the_quote(self):
        adapter = UsEquitiesAdapter()
        with patch.object(adapter, "_get_json", return_value=_yahoo_payload([100.0, 103.0])):
            quote = adapter.fetch_quote(symbol="AAPL", name="Apple Inc.")
        self.assertEqual(quote.exchange_timezone, "America/New_York")
        payload = quote.to_payload()
        local = payload["timestamp_exchange_local"]
        self.assertTrue("T" in local and ("-04:00" in local or "-05:00" in local))

    def test_india_timezone_is_asia_kolkata_and_offset_is_plus_0530(self):
        adapter = IndiaEquitiesAdapter()
        payload = _yahoo_payload([1400.0, 1450.5])
        payload["chart"]["result"][0]["meta"] = {"exchangeTimezoneName": "Asia/Kolkata"}
        with patch.object(adapter, "_get_json", return_value=payload):
            quote = adapter.fetch_quote(symbol="RELIANCE", name="Reliance Industries Ltd.")
        self.assertEqual(quote.exchange_timezone, "Asia/Kolkata")
        self.assertTrue(quote.to_payload()["timestamp_exchange_local"].endswith("+05:30"))

    def test_invalid_timezone_is_not_guessed(self):
        adapter = UsEquitiesAdapter()
        payload = _yahoo_payload([100.0, 103.0])
        payload["chart"]["result"][0]["meta"] = {"exchangeTimezoneName": "Not/AZone"}
        with patch.object(adapter, "_get_json", return_value=payload):
            quote = adapter.fetch_quote(symbol="AAPL", name="Apple Inc.")
        self.assertIsNone(quote.exchange_timezone)
        self.assertIsNone(quote.to_payload()["timestamp_exchange_local"])

    def test_ecb_reference_fixing_claims_no_exchange_timezone(self):
        """A daily reference fixing has no session; no timezone is invented."""
        adapter = EcbForexAdapter()
        with patch.object(adapter, "_get", return_value=ECB_CSV):
            quote = adapter.fetch_quote(symbol="EURUSD", name="Euro / US Dollar")
        self.assertIsNone(quote.exchange_timezone)
        self.assertIsNone(quote.to_payload()["timestamp_exchange_local"])

    def test_quote_rejects_unknown_iana_timezone(self):
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            MarketQuote(
                symbol="AAPL", name="Apple Inc.", asset_class="equity",
                market_group="us", exchange="NASDAQ", currency="USD",
                last=100.0, timestamp=datetime(2026, 11, 26, tzinfo=timezone.utc),
                retrieved_at=datetime(2026, 11, 26, tzinfo=timezone.utc),
                status=DataStatus.HISTORICAL, source="manual-review",
                exchange_timezone="Mars/Olympus",
            )


class BinanceAdapterRegistryTests(unittest.TestCase):
    def test_crypto_registry_uses_binance_public_provider(self):
        self.assertIsInstance(ADAPTERS["crypto"], BinanceCryptoAdapter)
        manifest = adapter_manifest()
        crypto = next(item for item in manifest["adapters"] if item["name"] == "binance-public-crypto")
        self.assertEqual(crypto["market_group"], "crypto")
        self.assertEqual(crypto["preferred_status"], "historical")
        self.assertFalse(crypto["requires_attestation"])
        # The delayed, attested aggregated provider remains available explicitly.
        aggregated = next(item for item in manifest["adapters"] if item["name"] == "coingecko-public")
        self.assertEqual(aggregated["preferred_status"], "delayed")
        self.assertTrue(aggregated["requires_attestation"])




class ExplicitCryptoProviderRoutingTests(unittest.TestCase):
    def test_crypto_instrument_can_select_coingecko_without_blending(self):
        with patch.object(
            ADAPTERS["crypto_aggregated"], "fetch_quote",
            return_value=MarketQuote(
                symbol="BTCUSD", name="Bitcoin", asset_class="digital_assets",
                market_group="crypto", exchange="Multi-venue", currency="USD",
                last=50000, timestamp=datetime.now(timezone.utc),
                retrieved_at=datetime.now(timezone.utc), status=DataStatus.HISTORICAL,
                source="coingecko-public", quote_type="mid",
            ),
        ) as aggregator, patch.object(ADAPTERS["crypto"], "fetch_quote") as exchange:
            rows = quotes_for_instruments([{
                "symbol":"BTCUSD", "name":"Bitcoin", "market":"digital_assets",
                "market_group":"crypto", "venue":"Multi-venue", "currency":"USD",
                "provider":"coingecko-public",
            }])
        aggregator.assert_called_once()
        exchange.assert_not_called()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].source, "coingecko-public")


class BinanceAndCoinGeckoRegistryTests(unittest.TestCase):
    def test_both_crypto_sources_remain_available_without_collapsing_groups(self):
        self.assertIsInstance(ADAPTERS["crypto"], BinanceCryptoAdapter)
        self.assertIsInstance(ADAPTERS["crypto_aggregated"], CoinGeckoCryptoAdapter)
        self.assertEqual(ADAPTERS["crypto"].capability.market_group, "crypto")
        self.assertEqual(ADAPTERS["crypto_aggregated"].capability.market_group, "crypto")
        manifest = adapter_manifest()
        names = {item["name"] for item in manifest["adapters"]}
        self.assertIn("binance-public-crypto", names)
        self.assertIn("coingecko-public", names)

class QuoteRoutingTests(unittest.TestCase):
    def test_unknown_market_group_is_contained_as_unavailable(self):
        quotes = quotes_for_instruments([{
            "symbol": "MYSTERY", "name": "Mystery", "market": "equities",
            "market_group": "atlantis", "venue": "X", "currency": "USD",
        }])
        self.assertEqual(len(quotes), 1)
        self.assertEqual(quotes[0].status, DataStatus.UNAVAILABLE)
        self.assertIn("no adapter", quotes[0].reason)

    def test_adapter_exception_does_not_break_the_batch(self):
        us = ADAPTERS["us"]
        crypto = ADAPTERS["crypto"]
        with patch.object(us, "fetch_quote", side_effect=RuntimeError("boom")), \
             patch.object(crypto, "fetch_quote", side_effect=ProviderError("down")):
            quotes = quotes_for_instruments([
                {"symbol": "AAPL", "name": "Apple Inc.", "market": "equities",
                 "market_group": "us", "venue": "NASDAQ", "currency": "USD"},
                {"symbol": "BTCUSD", "name": "Bitcoin", "market": "digital_assets",
                 "market_group": "crypto", "venue": "Multi-venue", "currency": "USD"},
            ])
        self.assertEqual(len(quotes), 2)
        self.assertTrue(all(q.status is DataStatus.UNAVAILABLE for q in quotes))
        self.assertIsNone(quotes[0].last)
        self.assertIsNone(quotes[1].last)

    def test_quotes_are_json_serializable_without_attested_sources(self):
        adapter = UsEquitiesAdapter()
        with patch.object(adapter, "_get_json", return_value=_yahoo_payload([100.0, 101.0])):
            quote = adapter.fetch_quote(symbol="AAPL", name="Apple Inc.")
        payload = quote.to_payload()
        self.assertNotIn("attested_sources", payload)
        encoded = json.dumps(payload)
        self.assertIn("yahoo-us-equities", encoded)



class AllTickEvaluationGateTests(unittest.TestCase):
    """The feed stays non-operational until entitlement and display rights exist."""

    def test_alltick_is_not_registered_as_an_active_adapter(self):
        from app.provider_adapters import ADAPTERS
        self.assertNotIn("alltick", ADAPTERS)
        self.assertNotIn("alltick-websocket", {
            adapter.capability.name for adapter in ADAPTERS.values()
        })

    def test_attestation_alone_cannot_authorize_alltick(self):
        from app.data_licensing_gate import DataLicensingGate
        gate = DataLicensingGate(license_review_completed=True)
        result = gate.validate("alltick-websocket")
        self.assertFalse(result["authorized"])
        self.assertEqual(result["status"], "pending_license_review")



class AllTickConnectionManagerBoundaryTests(unittest.TestCase):
    def test_status_is_disabled_even_when_token_is_present(self):
        from app.provider_adapters import AllTickConnectionManager
        with patch.dict("os.environ", {"ALLTICK_API_TOKEN": "test-only-secret"}):
            status = AllTickConnectionManager(enabled=True).status()
        self.assertFalse(status["enabled"])
        self.assertEqual(status["status"], "disabled")
        self.assertFalse(status["authorized"])
        self.assertTrue(status["credential_configured"])

    def test_no_token_is_reported_without_exposing_value(self):
        from app.provider_adapters import AllTickConnectionManager
        with patch.dict("os.environ", {}, clear=True):
            status = AllTickConnectionManager().status()
        self.assertFalse(status["credential_configured"])
        self.assertNotIn("token", str(status).lower())
        self.assertEqual(status["connection_state"], "not_started")



class AllTickTickProtocolValidationTests(unittest.TestCase):
    def _tick(self, *, code="GOLD", price=2034.5, stamp=None, cmd_id=22998):
        from datetime import datetime, timezone
        event_ms = stamp if stamp is not None else int(
            datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc).timestamp() * 1000
        )
        return {"cmd_id": cmd_id, "data": {
            "code": code, "price": price, "tick_time": event_ms,
        }}

    def test_valid_tick_normalizes_event_and_retrieval_time_as_historical(self):
        from app.provider_adapters import parse_alltick_tick
        from datetime import datetime, timezone
        now = datetime(2026, 12, 3, 10, 0, 10, tzinfo=timezone.utc)
        parsed = parse_alltick_tick(
            self._tick(), expected_symbols={"GOLD"}, retrieved_at=now,
        )
        self.assertEqual(parsed["symbol"], "GOLD")
        self.assertEqual(parsed["last"], 2034.5)
        self.assertEqual(parsed["status"], DataStatus.HISTORICAL)
        self.assertEqual(parsed["source"], "alltick-websocket")
        self.assertLess(parsed["timestamp"], parsed["retrieved_at"])

    def test_supported_code_case_is_exact(self):
        from app.provider_adapters import parse_alltick_tick
        from datetime import datetime, timezone
        now = datetime(2026, 12, 3, 10, 0, 10, tzinfo=timezone.utc)
        parsed = parse_alltick_tick(
            self._tick(code="Silver"),
            expected_symbols={"Silver"},
            retrieved_at=now,
        )
        self.assertEqual(parsed["symbol"], "Silver")
        with self.assertRaises(ProviderError):
            parse_alltick_tick(
                self._tick(code="SILVER"),
                expected_symbols={"Silver"},
                retrieved_at=now,
            )

    def test_rejects_wrong_command_malformed_prices_unknown_code_and_stale_ticks(self):
        from app.provider_adapters import parse_alltick_tick
        from datetime import datetime, timezone
        now = datetime(2026, 12, 3, 10, 0, 10, tzinfo=timezone.utc)
        cases = [
            (self._tick(cmd_id=22002), "wrong command"),
            (self._tick(price=float("nan")), "nonfinite price"),
            (self._tick(price=0), "zero price"),
            (self._tick(code="UNKNOWN"), "unknown code"),
            (self._tick(stamp=1), "stale event"),
            ({"cmd_id": 22998, "data": []}, "bad payload"),
            ({"cmd_id": 22998, "data": {"code": "GOLD", "price": True,
                                        "tick_time": 1796292010000}}, "bool price"),
        ]
        for message, _reason in cases:
            with self.subTest(reason=_reason):
                with self.assertRaises(ProviderError):
                    parse_alltick_tick(
                        message, expected_symbols={"GOLD"},
                        retrieved_at=now,
                    )

    def test_rejects_millisecond_timestamp_with_future_skew_and_naive_clock(self):
        from app.provider_adapters import parse_alltick_tick
        from datetime import datetime, timezone
        now = datetime(2026, 12, 3, 10, 0, 10, tzinfo=timezone.utc)
        future_ms = int(datetime(2026, 12, 3, 10, 1, tzinfo=timezone.utc).timestamp() * 1000)
        with self.assertRaises(ProviderError):
            parse_alltick_tick(
                self._tick(stamp=future_ms), expected_symbols={"GOLD"},
                retrieved_at=now,
            )
        with self.assertRaises(ProviderError):
            parse_alltick_tick(
                self._tick(), expected_symbols={"GOLD"},
                retrieved_at=datetime(2026, 12, 3, 10, 0, 10),
            )

    def test_price_boolean_and_non_integer_event_timestamp_are_rejected(self):
        from app.provider_adapters import parse_alltick_tick
        from datetime import datetime, timezone
        now = datetime(2026, 12, 3, 10, 0, 10, tzinfo=timezone.utc)
        for price, stamp in ((True, 1796292010000), (2034.5, 1796292010.5)):
            message = self._tick(price=price, stamp=stamp)
            with self.assertRaises(ProviderError):
                parse_alltick_tick(
                    message, expected_symbols={"GOLD"}, retrieved_at=now,
                )



if __name__ == "__main__":
    unittest.main()
