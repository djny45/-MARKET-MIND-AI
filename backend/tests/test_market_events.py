import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app.market_events import query_market_events, store_market_events


def event(event_type="trade", payload=None, event_id="trade-1"):
    return {
        "event_id": event_id, "instrument_id": "crypto:venue:BTCUSDT",
        "event_type": event_type, "provider": "test-provider", "venue": "TEST",
        "event_time": "2026-10-31T10:00:00Z",
        "received_at": "2026-10-31T10:00:01+00:00",
        "sequence_number": 1, "status": "historical", "currency": "USDT",
        "payload": payload or {"price": 60000, "quantity": 0.2, "side": "buy"},
    }


class HistoricalMarketEventTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp.name, "test.sqlite")
        self.env = patch.dict(os.environ, {"MARKET_MIND_DB": self.db_path})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_trade_import_query_and_provenance(self):
        result = store_market_events([event()])
        self.assertEqual(result["inserted"], 1)
        found = query_market_events(instrument_id="crypto:venue:BTCUSDT", event_type="trade")
        self.assertEqual(found["count"], 1)
        self.assertEqual(found["events"][0]["provider"], "test-provider")
        self.assertEqual(found["events"][0]["payload"]["side"], "buy")
        self.assertEqual(len(found["events"][0]["payload_sha256"]), 64)

    def test_existing_database_gets_quality_column_without_losing_rows(self):
        # Reproduce the pre-PR schema: all existing columns, but no quality_json.
        with sqlite3.connect(self.db_path) as connection:
            connection.execute("""
                CREATE TABLE market_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL,
                    instrument_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    venue TEXT NOT NULL,
                    event_time TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    sequence_number INTEGER,
                    status TEXT NOT NULL,
                    currency TEXT,
                    unit TEXT,
                    payload_json TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    inserted_at TEXT NOT NULL,
                    UNIQUE(provider, venue, instrument_id, event_type, event_id)
                )
            """)
            connection.execute("""
                INSERT INTO market_events (
                    event_id, instrument_id, event_type, provider, venue,
                    event_time, received_at, sequence_number, status, currency,
                    unit, payload_json, payload_sha256, inserted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                "legacy-trade", "crypto:venue:BTCUSDT", "trade", "legacy-provider",
                "LEGACY", "2026-10-31T10:00:00+00:00", "2026-10-31T10:00:01+00:00",
                7, "historical", "USDT", None,
                '{"price":60000,"quantity":0.2,"side":"buy"}', "a" * 64,
                "2026-10-31T10:00:02+00:00",
            ))

        # Opening through the public query path applies the additive migration.
        found = query_market_events(instrument_id="crypto:venue:BTCUSDT")
        self.assertEqual(found["count"], 1)
        self.assertEqual(found["events"][0]["event_id"], "legacy-trade")
        self.assertEqual(found["events"][0]["quality"], {})

        # Reopening is idempotent and the original row remains intact.
        again = query_market_events(instrument_id="crypto:venue:BTCUSDT")
        self.assertEqual(again["count"], 1)
        self.assertEqual(again["events"][0]["payload"]["side"], "buy")
        with sqlite3.connect(self.db_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(market_events)")}
        self.assertIn("quality_json", columns)

    def test_idempotent_import_ignores_duplicate_provider_event(self):
        item = event()
        self.assertEqual(store_market_events([item])["inserted"], 1)
        result = store_market_events([item])
        self.assertEqual(result["inserted"], 0)
        self.assertEqual(result["duplicates_ignored"], 1)

    def test_quote_validation_rejects_crossed_market(self):
        item = event("quote", {"bid_price": 101, "ask_price": 100, "bid_size": 1, "ask_size": 1}, "q-1")
        with self.assertRaises(ValueError):
            store_market_events([item])

    def test_order_book_snapshot_validation(self):
        payload = {"bids": [{"price": 100, "quantity": 2}], "asks": [{"price": 101, "quantity": 3}]}
        self.assertEqual(store_market_events([event("order_book_snapshot", payload, "ob-1")])["inserted"], 1)

    def test_event_types_validate_required_fields(self):
        cases = [
            ("open_interest", {"value": 5}),
            ("funding", {"rate": 0.01, "interval": "8h"}),
            ("fx_rate", {"rate": 1.1, "base": "EUR", "quote": "EUR", "rate_type": "reference"}),
        ]
        for kind, payload in cases:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                store_market_events([event(kind, payload, kind + "-1")])

    def test_order_book_delta_and_liquidation_are_stored_with_quality(self):
        delta = event("order_book_delta", {
            "previous_sequence_number": 7,
            "bids": [{"price": 60000, "quantity": 0.5}],
            "asks": [{"price": 60010, "quantity": 0}],
        }, "delta-1")
        delta["quality"] = {"fixture": True, "sequence_complete": False}
        liquidation = event("liquidation", {
            "side": "buy", "price": 59900, "quantity": 0.3, "currency": "USDT",
        }, "liq-1")
        result = store_market_events([delta, liquidation])
        self.assertEqual(result["inserted"], 2)
        found = query_market_events(instrument_id="crypto:venue:BTCUSDT", limit=10)
        by_id = {item["event_id"]: item for item in found["events"]}
        self.assertEqual(by_id["delta-1"]["quality"]["sequence_complete"], False)
        self.assertEqual(by_id["delta-1"]["payload"]["previous_sequence_number"], 7)
        self.assertEqual(by_id["liq-1"]["payload"]["side"], "buy")

    def test_invalid_order_book_delta_is_rejected(self):
        item = event("order_book_delta", {
            "previous_sequence_number": 3,
            "bids": [{"price": 100, "quantity": 1}, {"price": 100, "quantity": 2}],
        }, "delta-invalid")
        with self.assertRaisesRegex(ValueError, "duplicate price"):
            store_market_events([item])

    def test_timezone_is_mandatory_and_sequence_nonnegative(self):
        item = event()
        item["event_time"] = "2026-10-31T10:00:00"
        with self.assertRaises(ValueError):
            store_market_events([item])
        item = event()
        item["sequence_number"] = -1
        with self.assertRaises(ValueError):
            store_market_events([item])

    def test_query_time_range_and_validation(self):
        store_market_events([event()])
        self.assertEqual(query_market_events(start="2026-10-31T09:00:00Z")["count"], 1)
        with self.assertRaises(ValueError):
            query_market_events(start="2026-11-01T00:00:00Z", end="2026-10-01T00:00:00Z")
        with self.assertRaises(ValueError):
            query_market_events(limit=5001)


if __name__ == "__main__":
    unittest.main()
