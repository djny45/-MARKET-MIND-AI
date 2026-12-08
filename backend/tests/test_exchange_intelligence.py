"""Tests for the integrated public-exchange intelligence extension."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from app.exchange_intelligence import (
    CAPABILITIES,
    capabilities_manifest,
    coinbase_recent_trades,
    deribit_options_chain,
    fear_greed_index,
    funding_open_interest,
    gold_token_quote,
    gold_venue_quotes,
    hyperliquid_funding_open_interest,
    order_book_summary,
    venue_quote,
    venue_snapshot,
)
from app.market_data import DataStatus
from app.market_quotes import MarketQuote
from app.provider_adapters import ProviderError


class CapabilityTests(unittest.TestCase):
    def test_all_report_sources_have_capabilities(self):
        self.assertEqual(len(CAPABILITIES), 8)
        for name in ("okx-public", "coinbase-public", "bybit-public", "kraken-public",
                     "deribit-public", "hyperliquid-public", "alternative-sentiment",
                     "coingecko-gold-token"):
            self.assertIn(name, CAPABILITIES)

    def test_no_credentials_and_no_live_claim(self):
        manifest = capabilities_manifest()
        self.assertFalse(manifest["third_party_endpoints_used"])
        self.assertFalse(manifest["execution"]["broker_execution"])
        for adapter in manifest["adapters"]:
            self.assertTrue(adapter["requires_attestation"] or
                            adapter["name"] == "alternative-sentiment")

    def test_gold_is_labelled_tokenized_not_spot(self):
        cap = CAPABILITIES["coingecko-gold-token"]
        self.assertIn("tokenized_gold", cap.asset_classes)
        self.assertIn("not interchangeable with spot/futures gold", cap.limitations[0])


class VenueQuoteTests(unittest.TestCase):
    def test_okx_quote_uses_existing_contract_and_historical_status(self):
        payload = {"code": "0", "data": [{
            "instId": "BTC-USDT", "last": "60000.5",
            "bidPx": "60000", "askPx": "60001",
        }]}
        with patch("app.exchange_intelligence._fetch", return_value=payload):
            quote = venue_quote("okx", "BTCUSDT")
        self.assertIsInstance(quote, MarketQuote)
        self.assertEqual(quote.status, DataStatus.HISTORICAL)
        self.assertEqual(quote.last, 60000.5)
        self.assertEqual(quote.source, "okx-public")
        self.assertIsNone(quote.bid)  # quotes carry no executable bid/ask
        self.assertIsNone(quote.ask)

    def test_venue_failure_becomes_unavailable_with_reason(self):
        with patch("app.exchange_intelligence._fetch",
                   side_effect=ProviderError("okx-public returned HTTP 429 (Retry-After: 20s)")):
            quote = venue_quote("okx", "BTCUSDT")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("Retry-After", quote.reason or "")

    def test_unsupported_venue_is_unavailable(self):
        quote = venue_quote("mystery", "BTCUSDT")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)

    def test_coinbase_reference_rate_is_not_a_forex_quote(self):
        cap = CAPABILITIES["coinbase-public"]
        self.assertIn("reference_rate", cap.asset_classes)
        self.assertTrue(any("not an executable forex quote" in n for n in cap.limitations))


class DerivativesTests(unittest.TestCase):
    def test_funding_and_oi_keep_provider_timestamps(self):
        funding = {"data": [{
            "fundingRate": "0.0001", "fundingTime": "1795708800000",
        }]}
        oi = {"data": [{"oiUsd": "1929248672.77", "ts": "1795699532498"}]}
        with patch("app.exchange_intelligence._fetch", side_effect=[funding, oi]):
            row = funding_open_interest()
        self.assertEqual(row["status"], "historical")
        self.assertEqual(row["funding_rate"], 0.0001)
        self.assertEqual(row["open_interest_usd"], 1929248672.77)
        self.assertTrue(row["funding_time"].startswith("2026"))
        self.assertTrue(row["retrieved_at"].startswith("2026"))

    def test_funding_queries_the_requested_swap_not_hardcoded_btc(self):
        funding = {"data": [{
            "instId": "ETH-USDT-SWAP", "fundingRate": "0.0002",
            "fundingTime": "1795708800000",
        }]}
        oi = {"data": [{
            "instId": "ETH-USDT-SWAP", "oiUsd": "12345.6",
            "ts": "1795699532498",
        }]}
        with patch("app.exchange_intelligence._fetch",
                   side_effect=[funding, oi]) as fetch:
            row = funding_open_interest("ETH-USDT-SWAP")
        self.assertEqual(row["status"], "historical")
        self.assertEqual(row["symbol"], "ETH-USDT-SWAP")
        self.assertEqual(
            [call.args for call in fetch.call_args_list],
            [
                ("okx_funding", {"instId": "ETH-USDT-SWAP"}),
                ("okx_oi", {"instId": "ETH-USDT-SWAP"}),
            ],
        )

    def test_mismatched_provider_symbol_is_unavailable(self):
        funding = {"data": [{
            "instId": "BTC-USDT-SWAP", "fundingRate": "0.0001",
        }]}
        with patch("app.exchange_intelligence._fetch", return_value=funding):
            row = funding_open_interest("ETH-USDT-SWAP")
        self.assertEqual(row["status"], "unavailable")
        self.assertIn("symbol mismatch", row["reason"])
        self.assertNotIn("funding_rate", row)

    def test_depth_is_resting_orders_not_executed_trades(self):
        payload = {"data": [{
            "bids": [["100", "2"], ["99", "1"]],
            "asks": [["101", "3"], ["102", "1"]],
        }]}
        with patch("app.exchange_intelligence._fetch", return_value=payload):
            row = order_book_summary()
        self.assertAlmostEqual(row["bid_depth_usd"], 299.0)
        self.assertAlmostEqual(row["ask_depth_usd"], 405.0)
        self.assertIn("not executed trades", row["data_note"])

    def test_depth_failure_is_unavailable(self):
        with patch("app.exchange_intelligence._fetch", side_effect=ProviderError("HTTP 503")):
            row = order_book_summary()
        self.assertEqual(row["status"], "unavailable")
        self.assertIn("reason", row)


class SentimentAndGoldTests(unittest.TestCase):
    def test_fear_greed_carries_value_classification_and_timestamp(self):
        payload = {"data": [{
            "value": "11", "value_classification": "Extreme Fear",
            "timestamp": "1795651200",
        }]}
        with patch("app.exchange_intelligence._fetch", return_value=payload):
            row = fear_greed_index()
        self.assertEqual(row["value"], 11)
        self.assertEqual(row["classification"], "Extreme Fear")
        self.assertTrue(row["timestamp"].startswith("2026"))
        self.assertEqual(row["status_label"], "HISTORICAL")

    def test_fear_greed_out_of_range_is_unavailable(self):
        with patch("app.exchange_intelligence._fetch",
                   return_value={"data": [{"value": "999", "timestamp": "1"}]}):
            row = fear_greed_index()
        self.assertEqual(row["status"], "unavailable")

    def test_gold_quote_uses_tokenized_source(self):
        payload = {"pax-gold": {"usd": 3559.46, "last_updated_at": 1795699551}}
        with patch("app.exchange_intelligence._fetch", return_value=payload):
            quote = gold_token_quote()
        self.assertEqual(quote.source, "coingecko-gold-token")
        self.assertEqual(quote.symbol, "PAXG")
        self.assertEqual(quote.status, DataStatus.HISTORICAL)
        self.assertEqual(quote.timestamp.tzinfo, timezone.utc)

    def test_gold_unavailable_has_no_price(self):
        with patch("app.exchange_intelligence._fetch", side_effect=ProviderError("HTTP 429")):
            quote = gold_token_quote()
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)


class GoldVenueCoverageTests(unittest.TestCase):
    def test_gold_representations_are_distinct_and_tagged(self):
        payloads = [
            {"code": "0", "data": [{
                "instId": "XAU-USDT-SWAP", "last": "3804.6",
                "bidPx": "3804.5", "askPx": "3804.7", "ts": "1795708800000",
            }]},
            {"code": "0", "data": [{
                "instId": "XAUT-USDT", "last": "3766.2",
                "bidPx": "3766.1", "askPx": "3766.3", "ts": "1795708801000",
            }]},
            {"code": "0", "data": [{
                "instId": "PAXG-USDT", "last": "3771.3",
                "bidPx": "3771.2", "askPx": "3771.4", "ts": "1795708802000",
            }]},
        ]
        with patch("app.exchange_intelligence._fetch", side_effect=payloads):
            row = gold_venue_quotes()
        self.assertEqual(row["count"], 3)
        classes = {item["symbol"]: item["instrument_class"] for item in row["instruments"]}
        self.assertEqual(classes["XAU-USDT-SWAP"], "gold_perpetual")
        self.assertEqual(classes["XAUT-USDT"], "tokenized_gold")
        self.assertEqual(classes["PAXG-USDT"], "tokenized_gold")
        for item in row["instruments"]:
            self.assertEqual(item["status"], "historical")
            self.assertEqual(item["source"], "okx-public")
            self.assertIn("not spot gold", item["note"])
        self.assertIn("never merged", row["data_note"])

    def test_one_failed_gold_venue_does_not_fabricate_a_price(self):
        payloads = [
            ProviderError("okx-public returned HTTP 503"),
            {"code": "0", "data": [{
                "instId": "XAUT-USDT", "last": "3766.2", "ts": "1795708801000",
            }]},
            {"code": "0", "data": [{
                "instId": "PAXG-USDT", "last": "3771.3", "ts": "1795708802000",
            }]},
        ]
        with patch("app.exchange_intelligence._fetch", side_effect=payloads):
            row = gold_venue_quotes()
        by_symbol = {item["symbol"]: item for item in row["instruments"]}
        self.assertEqual(by_symbol["XAU-USDT-SWAP"]["status"], "unavailable")
        self.assertNotIn("price", by_symbol["XAU-USDT-SWAP"])
        self.assertEqual(by_symbol["XAUT-USDT"]["status"], "historical")


class HyperliquidCoverageTests(unittest.TestCase):
    def test_funding_and_open_interest_are_tagged_with_derived_usd(self):
        payload = [
            {"universe": [{"name": "BTC"}, {"name": "ETH"}]},
            [{
                "funding": "0.0000125", "openInterest": "50462.30246",
                "markPx": "46153.0", "oraclePx": "46161.4",
                "premium": "-0.000138644",
            }],
        ]
        with patch("app.exchange_intelligence._hyperliquid_info", return_value=payload):
            row = hyperliquid_funding_open_interest("BTC")
        self.assertEqual(row["status"], "historical")
        self.assertEqual(row["symbol"], "BTC")
        self.assertAlmostEqual(row["funding_rate"], 0.0000125)
        self.assertAlmostEqual(row["open_interest_base"], 50462.30246)
        self.assertAlmostEqual(
            row["open_interest_usd"], 50462.30246 * 46153.0, places=5
        )
        self.assertIsNone(row["event_time"])
        self.assertIn("derived", row["note"])

    def test_unknown_asset_is_unavailable(self):
        payload = [{"universe": [{"name": "BTC"}]}, [{"funding": "0.00001"}]]
        with patch("app.exchange_intelligence._hyperliquid_info", return_value=payload):
            row = hyperliquid_funding_open_interest("NOPE")
        self.assertEqual(row["status"], "unavailable")
        self.assertIn("no asset context", row["reason"])


class OptionsChainAndTradesTests(unittest.TestCase):
    def test_deribit_chain_keeps_provider_mark_iv_and_bid_ask(self):
        payload = {"result": [{
            "instrument_name": "BTC-9DEC26-41000-P",
            "bid_price": 0.01, "ask_price": 0.011, "mark_price": 0.01043326,
            "mark_iv": 146.17, "underlying_price": 46060.64,
            "volume": 9.4, "open_interest": 7.5,
            "creation_timestamp": 1796584002579,
        }]}
        with patch("app.exchange_intelligence._fetch", return_value=payload):
            row = deribit_options_chain()
        self.assertEqual(row["status"], "historical")
        self.assertEqual(row["count"], 1)
        instrument = row["instruments"][0]
        self.assertEqual(instrument["mark_iv"], 146.17)
        self.assertEqual(instrument["bid_price"], 0.01)
        self.assertIsNone(instrument["event_time"])
        self.assertIn("provider-published", row["note"])

    def test_coinbase_trades_keep_aggressor_side_and_notional(self):
        payload = [{
            "trade_id": 1171950403, "side": "sell",
            "size": "0.5", "price": "46000.00",
            "time": "2026-12-06T19:06:42.588618Z",
        }]
        with patch("app.exchange_intelligence._fetch", return_value=payload):
            row = coinbase_recent_trades()
        self.assertEqual(row["status"], "historical")
        trade = row["trades"][0]
        self.assertEqual(trade["aggressor_side"], "sell")
        self.assertEqual(trade["side_confidence"], "provider")
        self.assertAlmostEqual(trade["notional"], 23000.0)
        self.assertTrue(trade["event_time"].startswith("2026-12-06"))


if __name__ == "__main__":
    unittest.main()
