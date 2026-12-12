import unittest
from datetime import datetime, timezone

from app.market_event_schemas import parse_market_event
from app.market_event_replay import validate_event_replay


def trade(event_id, second, sequence, side="buy"):
    return {
        "event_id": event_id,
        "instrument_id": "crypto:venue:BTCUSDT",
        "event_type": "trade",
        "provider": "fixture-provider",
        "venue": "TEST",
        "event_time": f"2026-11-01T00:00:{second:02d}+00:00",
        "received_at": f"2026-11-01T00:01:{second:02d}+00:00",
        "sequence_number": sequence,
        "status": "historical",
        "currency": "USDT",
        "quality": {"fixture": True, "source_confidence": "unverified"},
        "payload": {"price": 60000, "quantity": 0.2, "side": side},
    }


class MarketEventSchemaTests(unittest.TestCase):
    def test_typed_trade_preserves_unknown_side_and_provenance(self):
        parsed = parse_market_event(trade("t-1", 1, 10, "unknown"))
        self.assertEqual(parsed.event_type, "trade")
        self.assertEqual(parsed.payload.side, "unknown")
        self.assertEqual(parsed.provider, "fixture-provider")
        self.assertTrue(parsed.quality["fixture"])

    def test_order_book_delta_update_and_delete_contract(self):
        base = trade("d-1", 1, 1)
        base["event_type"] = "order_book_delta"
        base["payload"] = {
            "previous_sequence_number": 0,
            "bids": [{"price": 100, "quantity": 2}],
            "asks": [{"price": 101, "quantity": 0}],
        }
        parsed = parse_market_event(base)
        self.assertEqual(parsed.payload.bids[0].quantity, 2)
        self.assertEqual(parsed.payload.asks[0].quantity, 0)
        base["payload"] = {
            "previous_sequence_number": 0,
            "bids": [{"price": 100, "quantity": 1}, {"price": 100, "quantity": 2}],
        }
        with self.assertRaises(ValueError):
            parse_market_event(base)

    def test_liquidation_funding_and_open_interest_have_typed_payloads(self):
        cases = [
            ("liquidation", {"side": "long", "price": 100, "quantity": 2, "currency": "USDT"}),
            ("funding", {"rate": 0.0001, "interval": "8h", "settlement_currency": "USDT"}),
            ("open_interest", {"value": 1200, "unit": "contracts"}),
        ]
        for event_type, payload in cases:
            item = trade(event_type + "-1", 1, 1)
            item["event_type"] = event_type
            item["payload"] = payload
            with self.subTest(event_type=event_type):
                self.assertEqual(parse_market_event(item).event_type, event_type)

    def test_naive_timestamps_and_unknown_event_types_are_rejected(self):
        item = trade("t-1", 1, 1)
        item["event_time"] = "2026-11-01T00:00:01"
        with self.assertRaises(ValueError):
            parse_market_event(item)
        item = trade("t-2", 2, 2)
        item["event_type"] = "untyped_event"
        with self.assertRaises(ValueError):
            parse_market_event(item)


class MarketEventReplayTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 1, 0, 10, tzinfo=timezone.utc)

    def test_replay_reports_sequence_gaps_stale_data_and_unknown_side(self):
        events = [
            trade("t-1", 1, 10, "buy"),
            trade("t-2", 2, 13, "unknown"),
        ]
        result = validate_event_replay(events, now=self.now, max_age_seconds=60)
        self.assertEqual(result["accepted_count"], 2)
        self.assertEqual(result["sequence_gaps"][0]["missing_count"], 2)
        self.assertEqual(result["stale_event_ids"], ["t-1", "t-2"])
        self.assertEqual(result["unknown_trade_side_event_ids"], ["t-2"])
        self.assertFalse(result["cvd_eligible"])

    def test_replay_rejects_duplicate_event_ids(self):
        item = trade("t-1", 1, 10)
        with self.assertRaisesRegex(ValueError, "duplicate event"):
            validate_event_replay([item, dict(item)], now=self.now)

    def test_replay_rejects_out_of_order_timestamps_and_sequences(self):
        later = trade("t-2", 2, 11)
        earlier = trade("t-1", 1, 12)
        with self.assertRaisesRegex(ValueError, "out-of-order event timestamp"):
            validate_event_replay([later, earlier], now=self.now)
        same_time_later_seq = trade("t-3", 2, 10)
        with self.assertRaisesRegex(ValueError, "out-of-order sequence"):
            validate_event_replay([later, same_time_later_seq], now=self.now)

    def test_replay_marks_fresh_fully_classified_trades_cvd_eligible(self):
        events = [trade("t-1", 1, 1), trade("t-2", 2, 2, "sell")]
        result = validate_event_replay(events, now=self.now, max_age_seconds=600)
        self.assertTrue(result["cvd_eligible"])
        self.assertEqual(result["stale_event_ids"], [])

    def test_replay_requires_datetime_aware_clock_and_valid_age_limit(self):
        with self.assertRaisesRegex(ValueError, "now must be a datetime"):
            validate_event_replay([], now="2026-11-01T00:10:00Z")
        with self.assertRaisesRegex(ValueError, "now must be a datetime"):
            validate_event_replay([], now=123)
        with self.assertRaisesRegex(ValueError, "now must include a timezone"):
            validate_event_replay([], now=datetime(2026, 11, 1))
        with self.assertRaisesRegex(ValueError, "max_age_seconds"):
            validate_event_replay([], now=self.now, max_age_seconds=-1)


if __name__ == "__main__":
    unittest.main()
