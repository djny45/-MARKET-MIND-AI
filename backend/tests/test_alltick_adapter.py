"""Tests for the evaluated AllTick read-only adapter (Issue #147)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import patch

from app.alltick_adapter import (
    ALLTICK_OFFICIAL_SYMBOLS,
    AllTickRestAdapter,
    AllTickWebSocketStateMachine,
    CMD_HEARTBEAT,
    CMD_PUSH_TRADE,
    CMD_SUBSCRIBE_TRADE,
    PROVIDER_NAME,
    REST_PROVIDER_NAME,
    alltick_evaluation_status,
)
from app.data_licensing_gate import DataLicensingGate
from app.market_data import DataStatus
from app.provider_adapters import ADAPTERS, adapter_manifest
from app.provider_policy import ProviderLimiter


class _AuthorizedGate(DataLicensingGate):
    def validate(self, provider_name: str) -> dict:
        return {"authorized": True, "status": "authorized", "reason": "test license granted"}


class AllTickRestAdapterTests(unittest.TestCase):
    def setUp(self):
        self._tick_clock = [1000.0]
        self.limiter = ProviderLimiter(clock=lambda: self._tick_clock[0], sleep=lambda dt: self._tick_clock.__setitem__(0, self._tick_clock[0] + dt))
        self.now = datetime(2026, 12, 29, 12, 0, 10, tzinfo=timezone.utc)
        self.event_ms = int((self.now - timedelta(seconds=5)).timestamp() * 1000)

    def _ok_fetcher(self, code: str, price: str = "2650.25"):
        def _fetch(url: str, headers: dict[str, str], timeout: float):
            self.assertIn("X-API-Key", headers)
            payload = {
                "ret": 200,
                "data": {"tick_list": [{"code": code, "price": price, "tick_time": self.event_ms}]},
            }
            return 200, json.dumps(payload).encode("utf-8")
        return _fetch

    def test_fails_closed_when_licensing_gate_blocks_even_with_token(self):
        adapter = AllTickRestAdapter(limiter=self.limiter, fetcher=self._ok_fetcher("GOLD"))
        with patch.dict("os.environ", {"ALLTICK_API_TOKEN": "secret-token"}):
            quote = adapter.fetch_quote("GOLD", now=self.now)
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("licensing gate", quote.reason or "")
        self.assertNotIn("secret-token", quote.reason or "")

    def test_fails_closed_without_api_token(self):
        adapter = AllTickRestAdapter(limiter=self.limiter, licensing_gate=_AuthorizedGate(), fetcher=self._ok_fetcher("GOLD"))
        with patch.dict("os.environ", {}, clear=True):
            quote = adapter.fetch_quote("GOLD", now=self.now)
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIn("ALLTICK_API_TOKEN", quote.reason or "")

    def test_unknown_and_malformed_symbols_return_unavailable(self):
        adapter = AllTickRestAdapter(limiter=self.limiter, licensing_gate=_AuthorizedGate(), fetcher=self._ok_fetcher("GOLD"))
        with patch.dict("os.environ", {"ALLTICK_API_TOKEN": "secret"}):
            for bad in ("UNKNOWN", "MCX:GOLD", "WTI", ""):
                quote = adapter.fetch_quote(bad, now=self.now)
                self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
                self.assertIsNone(quote.last)

    def test_auth_failure_and_rate_limits_429_605_606_fail_closed(self):
        for status_code, expected_word in [(401, "authentication"), (403, "authentication"), (429, "rate limit"), (605, "rate limit"), (606, "rate limit")]:
            self.limiter.clear_cache()
            adapter = AllTickRestAdapter(limiter=self.limiter, 
                licensing_gate=_AuthorizedGate(),
                fetcher=lambda url, headers, timeout, sc=status_code: (sc, b""),
            )
            with patch.dict("os.environ", {"ALLTICK_API_TOKEN": "secret"}):
                quote = adapter.fetch_quote("BTCUSDT", now=self.now)
            self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
            self.assertIn(expected_word, (quote.reason or "").lower())

    def test_all_official_symbols_normalize_with_provenance_and_attestation_gate(self):
        for code in ALLTICK_OFFICIAL_SYMBOLS:
            self.limiter.clear_cache()
            adapter = AllTickRestAdapter(limiter=self.limiter, licensing_gate=_AuthorizedGate(), fetcher=self._ok_fetcher(code, "123.45"))
            with patch.dict("os.environ", {"ALLTICK_API_TOKEN": "secret"}):
                unattested = adapter.fetch_quote(code, attested_sources=(), now=self.now)
                self.limiter.clear_cache()
                attested = adapter.fetch_quote(code, attested_sources=(REST_PROVIDER_NAME,), now=self.now)
            self.assertEqual(unattested.status, DataStatus.HISTORICAL)
            self.assertEqual(attested.status, DataStatus.LIVE)
            self.assertEqual(attested.last, 123.45)
            self.assertEqual(attested.source, REST_PROVIDER_NAME)
            self.assertEqual(attested.price_unit, ALLTICK_OFFICIAL_SYMBOLS[code].price_unit)
            self.assertEqual(attested.currency, ALLTICK_OFFICIAL_SYMBOLS[code].currency)

    def test_stale_tick_is_rejected_without_synthetic_fallback(self):
        stale_ms = int((self.now - timedelta(minutes=15)).timestamp() * 1000)
        adapter = AllTickRestAdapter(limiter=self.limiter, 
            licensing_gate=_AuthorizedGate(),
            fetcher=lambda u, h, t: (200, json.dumps({"ret": 200, "data": {"tick_list": [{"code": "GOLD", "price": "2600", "tick_time": stale_ms}]}}).encode()),
        )
        with patch.dict("os.environ", {"ALLTICK_API_TOKEN": "secret"}):
            quote = adapter.fetch_quote("GOLD", attested_sources=(REST_PROVIDER_NAME,), now=self.now)
        self.assertEqual(quote.status, DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("stale", (quote.reason or "").lower())


class AllTickWebSocketStateMachineTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 29, 12, 0, 10, tzinfo=timezone.utc)
        self.t1 = int((self.now - timedelta(seconds=3)).timestamp() * 1000)
        self.t2 = int((self.now - timedelta(seconds=2)).timestamp() * 1000)

    def test_enforces_max_5_codes_and_official_symbols(self):
        with self.assertRaises(ValueError):
            AllTickWebSocketStateMachine(["BTCUSDT", "ETHUSDT", "EURUSD", "USDJPY", "GOLD", "SILVER"])
        with self.assertRaises(ValueError):
            AllTickWebSocketStateMachine(["NOT_REAL"])

    def test_connect_blocks_without_license_and_subscribes_when_authorized(self):
        ws_blocked = AllTickWebSocketStateMachine(["GOLD"])
        with patch.dict("os.environ", {"ALLTICK_API_TOKEN": "secret"}):
            with self.assertRaises(PermissionError):
                ws_blocked.on_connect(self.now)
        self.assertEqual(ws_blocked.state, "blocked")

        ws = AllTickWebSocketStateMachine(["GOLD", "BTCUSDT"], licensing_gate=_AuthorizedGate(), attested_sources=(PROVIDER_NAME,))
        with patch.dict("os.environ", {"ALLTICK_API_TOKEN": "secret"}):
            sub = ws.on_connect(self.now)
        self.assertEqual(ws.state, "connected")
        self.assertEqual(sub["cmd_id"], CMD_SUBSCRIBE_TRADE)
        self.assertEqual(len(sub["data"]["symbol_list"]), 2)

    def test_heartbeat_duplicate_out_of_order_reconnect_and_clean_shutdown(self):
        ws = AllTickWebSocketStateMachine(["GOLD"], licensing_gate=_AuthorizedGate(), attested_sources=(PROVIDER_NAME,))
        with patch.dict("os.environ", {"ALLTICK_API_TOKEN": "secret"}):
            ws.on_connect(self.now)
        self.assertFalse(ws.heartbeat_due(self.now + timedelta(seconds=5)))
        self.assertTrue(ws.heartbeat_due(self.now + timedelta(seconds=10)))
        hb = ws.build_heartbeat_frame(self.now + timedelta(seconds=10))
        self.assertEqual(hb["cmd_id"], CMD_HEARTBEAT)

        q1 = ws.ingest_message({"cmd_id": CMD_PUSH_TRADE, "data": {"code": "GOLD", "price": "2650.5", "tick_time": self.t2}}, now=self.now)
        self.assertEqual(q1.status, DataStatus.LIVE)
        self.assertEqual(q1.last, 2650.5)

        dup = ws.ingest_message({"cmd_id": CMD_PUSH_TRADE, "data": {"code": "GOLD", "price": "2650.5", "tick_time": self.t2}}, now=self.now)
        self.assertEqual(dup.status, DataStatus.UNAVAILABLE)
        self.assertIn("duplicate", (dup.reason or "").lower())

        ooo = ws.ingest_message({"cmd_id": CMD_PUSH_TRADE, "data": {"code": "GOLD", "price": "2649.0", "tick_time": self.t1}}, now=self.now)
        self.assertEqual(ooo.status, DataStatus.UNAVAILABLE)
        self.assertIn("out-of-order", (ooo.reason or "").lower())

        reconn = ws.on_disconnect()
        self.assertTrue(reconn["reconnect"])
        self.assertEqual(reconn["resubscribe"]["cmd_id"], CMD_SUBSCRIBE_TRADE)
        self.assertGreaterEqual(reconn["backoff_seconds"], 1.0)

        ws.close()
        self.assertEqual(ws.state, "closed")
        self.assertFalse(ws.on_disconnect()["reconnect"])

    def test_manifest_exposes_evaluation_without_registering_active_adapter(self):
        manifest = adapter_manifest()
        self.assertNotIn("alltick", ADAPTERS)
        eval_names = [a["name"] for a in manifest.get("evaluated_adapters", [])]
        self.assertIn(PROVIDER_NAME, eval_names)
        status = alltick_evaluation_status()
        self.assertFalse(status["active"])
        self.assertFalse(status["broker_execution"])


if __name__ == "__main__":
    unittest.main()
