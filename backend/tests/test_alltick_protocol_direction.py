"""Focused contract tests for the AllTick WebSocket trade protocol.

These tests codify the official message directions:
- 22004: client subscription request (never a server tick)
- 22005: subscription acknowledgement
- 22998: server-pushed trade tick
- 22000 / 22001: heartbeat request / response
"""
import unittest
from datetime import datetime, timezone

from app.market_data import DataStatus
from app.provider_adapters import ProviderError, parse_alltick_tick


class AllTickProtocolDirectionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 3, 10, 0, 10, tzinfo=timezone.utc)
        self.event_ms = int(
            datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc).timestamp() * 1000
        )

    def tick(self, cmd_id=22998):
        return {
            "cmd_id": cmd_id,
            "data": {
                "code": "GOLD",
                "price": "2034.50",
                "tick_time": self.event_ms,
                "seq": self.event_ms,
            },
        }

    def parse(self, message):
        return parse_alltick_tick(
            message,
            expected_symbols={"GOLD"},
            retrieved_at=self.now,
        )

    def test_server_push_22998_is_accepted_as_historical_observation(self):
        parsed = self.parse(self.tick())
        self.assertEqual(parsed["symbol"], "GOLD")
        self.assertEqual(parsed["last"], 2034.5)
        self.assertEqual(parsed["status"], DataStatus.HISTORICAL)
        self.assertEqual(parsed["source"], "alltick-websocket")
        self.assertEqual(
            parsed["timestamp"],
            datetime.fromtimestamp(self.event_ms / 1000, tz=timezone.utc),
        )

    def test_subscription_request_22004_is_not_a_server_tick(self):
        with self.assertRaises(ProviderError):
            self.parse(self.tick(cmd_id=22004))

    def test_subscription_acknowledgement_22005_is_not_a_server_tick(self):
        with self.assertRaises(ProviderError):
            self.parse({
                "cmd_id": 22005,
                "ret": 200,
                "msg": "ok",
                "seq_id": 123,
                "data": {},
            })

    def test_heartbeat_request_and_response_are_not_ticks(self):
        for cmd_id in (22000, 22001):
            with self.subTest(cmd_id=cmd_id):
                with self.assertRaises(ProviderError):
                    self.parse(self.tick(cmd_id=cmd_id))

    def test_tick_price_string_is_accepted_but_bad_values_are_rejected(self):
        for price in ("0", "-1", "NaN", "Infinity", True, None):
            with self.subTest(price=price):
                message = self.tick()
                message["data"]["price"] = price
                with self.assertRaises(ProviderError):
                    self.parse(message)


if __name__ == "__main__":
    unittest.main()
