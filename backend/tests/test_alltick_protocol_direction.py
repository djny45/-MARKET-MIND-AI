"""Contract tests for the corrected AllTick WebSocket tick parser.

Official directions: 22004 subscription request, 22005 acknowledgement,
22998 server tick push, and 22000/22001 heartbeat request/response.
"""
import unittest
from datetime import datetime, timezone

from app.market_data import DataStatus
from app.provider_adapters import ProviderError, parse_alltick_tick


class AllTickTickParserOfficialProtocolTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 3, 10, 0, 10, tzinfo=timezone.utc)
        self.event_ms = int(
            datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc).timestamp() * 1000
        )

    def make_message(self, cmd_id=22998, price="2034.50"):
        return {
            "cmd_id": cmd_id,
            "data": {
                "code": "GOLD",
                "price": price,
                "tick_time": self.event_ms,
                "seq": self.event_ms,
            },
        }

    def parse(self, message):
        return parse_alltick_tick(
            message, expected_symbols={"GOLD"}, retrieved_at=self.now
        )

    def test_22998_server_tick_is_parsed_as_historical(self):
        parsed = self.parse(self.make_message())
        self.assertEqual(parsed["symbol"], "GOLD")
        self.assertEqual(parsed["last"], 2034.5)
        self.assertEqual(parsed["status"], DataStatus.HISTORICAL)

    def test_22004_subscription_request_is_rejected(self):
        with self.assertRaises(ProviderError):
            self.parse(self.make_message(cmd_id=22004))

    def test_22005_subscription_acknowledgement_is_rejected(self):
        with self.assertRaises(ProviderError):
            self.parse({
                "cmd_id": 22005, "ret": 200, "msg": "ok",
                "seq_id": 123, "data": {},
            })

    def test_heartbeat_messages_are_rejected_as_ticks(self):
        for cmd_id in (22000, 22001):
            with self.subTest(cmd_id=cmd_id):
                with self.assertRaises(ProviderError):
                    self.parse(self.make_message(cmd_id=cmd_id))

    def test_numeric_string_price_is_supported(self):
        self.assertEqual(self.parse(self.make_message())["last"], 2034.5)

    def test_invalid_prices_are_rejected(self):
        for price in ("0", "-1", "NaN", "Infinity", True, None):
            with self.subTest(price=price):
                with self.assertRaises(ProviderError):
                    self.parse(self.make_message(price=price))


if __name__ == "__main__":
    unittest.main()
