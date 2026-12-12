"""Contract tests for the unified four-market normalized quote model."""
import unittest
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError

from app.market_data import DataStatus, status_allowed_for_source
from app.market_quotes import MarketQuote


def _ts() -> datetime:
    return datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)


class MarketQuoteContractTests(unittest.TestCase):
    def test_unavailable_is_a_first_class_status(self):
        self.assertEqual(DataStatus.UNAVAILABLE.value, "unavailable")
        self.assertTrue(status_allowed_for_source(DataStatus.UNAVAILABLE, "coingecko-public"))
        # An UNAVAILABLE quote must not be accepted as a LIVE claim.
        self.assertNotEqual(DataStatus.UNAVAILABLE, DataStatus.LIVE)

    def test_quote_requires_attribution_and_status(self):
        quote = MarketQuote(
            symbol="NIFTY50", name="NIFTY 50", asset_class="index",
            exchange="NSE", currency="INR", last=24600.5,
            timestamp=_ts(), retrieved_at=_ts(),
            status=DataStatus.UNAVAILABLE, source="nse-public",
            reason="licensing review pending",
        )
        self.assertEqual(quote.asset_class, "index")
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertEqual(quote.reason, "licensing review pending")

    def test_live_requires_attested_source(self):
        with self.assertRaises(ValidationError):
            MarketQuote(
                symbol="BTCUSD", name="Bitcoin", asset_class="crypto",
                exchange="BINANCE", currency="USD", last=100.0,
                timestamp=_ts(), retrieved_at=_ts(),
                status=DataStatus.LIVE, source="unattested-source",
            )

    def test_quote_has_no_executable_bid_ask_by_default(self):
        quote = MarketQuote(
            symbol="EURUSD", name="Euro / US Dollar", asset_class="forex",
            exchange="reference", currency="USD", last=1.08,
            timestamp=_ts(), retrieved_at=_ts(),
            status=DataStatus.DELAYED, source="ecb-reference",
            attested_sources=frozenset({"ecb-reference"}),
        )
        self.assertIsNone(quote.bid)
        self.assertIsNone(quote.ask)
        self.assertEqual(quote.quote_type, "indicative")

    def test_synthetic_quote_is_forbidden_from_claiming_live(self):
        with self.assertRaises(ValidationError):
            MarketQuote(
                symbol="BTCUSD", name="Bitcoin", asset_class="crypto",
                exchange="fixture", currency="USD", last=100.0,
                timestamp=_ts(), retrieved_at=_ts(),
                status=DataStatus.SYNTHETIC, source="binance-public",
            )

    def test_reserved_fixture_source_cannot_be_relabelled(self):
        attested = frozenset({"synthetic-fixture"})
        for status in (
            DataStatus.LIVE,
            DataStatus.DELAYED,
            DataStatus.HISTORICAL,
        ):
            with self.subTest(status=status):
                with self.assertRaisesRegex(ValidationError, "reserved"):
                    MarketQuote(
                        symbol="BTCUSD", name="Bitcoin", asset_class="crypto",
                        exchange="fixture", currency="USD", last=100.0,
                        timestamp=_ts(), retrieved_at=_ts(),
                        status=status, source="synthetic-fixture",
                        attested_sources=attested,
                    )

    def test_payload_timestamps_are_normalized_to_utc(self):
        india = timezone(timedelta(hours=5, minutes=30))
        quote = MarketQuote(
            symbol="RELIANCE", name="Reliance Industries Ltd.",
            asset_class="equity", market_group="india", exchange="NSE",
            currency="INR", last=1450.5,
            timestamp=datetime(2026, 11, 25, 12, 0, tzinfo=india),
            retrieved_at=datetime(2026, 11, 25, 12, 1, tzinfo=india),
            status=DataStatus.HISTORICAL, source="manual-review",
            exchange_timezone="Asia/Kolkata",
        )
        payload = quote.to_payload()
        self.assertIs(quote.timestamp.tzinfo, timezone.utc)
        self.assertIs(quote.retrieved_at.tzinfo, timezone.utc)
        self.assertEqual(payload["timestamp"], "2026-11-25T06:30:00Z")
        self.assertEqual(payload["retrieved_at"], "2026-11-25T06:31:00Z")
        self.assertEqual(
            payload["timestamp_exchange_local"], "2026-11-25T12:00:00+05:30"
        )


if __name__ == "__main__":
    unittest.main()
