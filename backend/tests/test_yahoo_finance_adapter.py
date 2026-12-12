import unittest
from unittest.mock import patch
from datetime import datetime, timezone

from app.market_data import DataStatus
from app.yahoo_finance_adapter import YahooFinanceAdapter


def chart_payload():
    return {
        "chart": {
            "error": None,
            "result": [{
                "timestamp": [1767225600, 1767312000],
                "indicators": {
                    "quote": [{
                        "open": [100, 101], "high": [103, 104], "low": [99, 100],
                        "close": [102, 103], "volume": [1000, 1100],
                    }],
                    "adjclose": [{"adjclose": [101.5, 102.7]}],
                },
            }],
        },
    }

class YahooFinanceAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_maps_chart_response_to_normalized_historical_batch(self):
        adapter = YahooFinanceAdapter()
        with patch.object(adapter, "_fetch_chart", return_value=chart_payload()):
            batch = await adapter.get_bars("aapl", "1d", 1)
        self.assertEqual(batch.symbol, "AAPL")
        self.assertEqual(batch.status, DataStatus.HISTORICAL)
        self.assertEqual(batch.source, "yahoo-finance-chart")
        self.assertEqual(len(batch.bars), 1)
        self.assertEqual(batch.bars[0].close, 103.0)
        self.assertEqual(batch.bars[0].adjusted_close, 102.7)
        self.assertTrue(batch.warnings)

    async def test_skips_non_finite_negative_volume_and_invalid_ohlc_rows(self):
        payload = chart_payload()
        result = payload["chart"]["result"][0]
        result["timestamp"].extend([1767398400, 1767484800, 1767571200, 1767657600])
        quote = result["indicators"]["quote"][0]
        quote["open"].extend([float("nan"), 101, 101, 101])
        quote["high"].extend([104, float("inf"), 104, 104])
        quote["low"].extend([100, 100, 100, 105])
        quote["close"].extend([103, 103, 103, 102])
        quote["volume"].extend([1000, 1000, -1, 1000])
        adapter = YahooFinanceAdapter()
        with patch.object(adapter, "_fetch_chart", return_value=payload):
            batch = await adapter.get_bars("AAPL", "1d", 100)
        self.assertEqual(len(batch.bars), 2)
        self.assertEqual([bar.close for bar in batch.bars], [102.0, 103.0])

    async def test_rejects_invalid_symbol_interval_and_limit(self):
        adapter = YahooFinanceAdapter()
        for args in [("", "1d", 5), ("AAPL", "5m", 5), ("AAPL", "4h", 5), ("AAPL", "1d", 0), ("AAPL", "1d", 5001)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                await adapter.get_bars(*args)

    async def test_empty_provider_result_raises_clear_error(self):
        adapter = YahooFinanceAdapter()
        payload = {"chart": {"error": None, "result": [{"timestamp": [], "indicators": {"quote": [{}]}}]}}
        with patch.object(adapter, "_fetch_chart", return_value=payload):
            with self.assertRaisesRegex(ValueError, "No OHLCV bars"):
                await adapter.get_bars("AAPL")

    async def test_rejects_unsupported_four_hour_interval_without_fetching(self):
        adapter = YahooFinanceAdapter()
        with patch.object(adapter, "_fetch_chart") as fetch:
            with self.assertRaisesRegex(ValueError, "4h is not supported"):
                await adapter.get_bars("AAPL", "4h", 100)
        fetch.assert_not_called()

    def test_chart_error_payload_is_rejected_by_fetch(self):
        """chart.error must be rejected in _fetch_chart, not bypassed via cache."""
        import io
        import json as _json

        adapter = YahooFinanceAdapter()
        error_payload = _json.dumps(
            {"chart": {"error": {"description": "No data found"}, "result": None}}
        ).encode("utf-8")
        mock_response = io.BytesIO(error_payload)
        mock_response.__enter__ = lambda self: mock_response
        mock_response.__exit__ = lambda self, *exc: False
        with patch("app.yahoo_finance_adapter.open_no_redirect", return_value=mock_response):
            with self.assertRaisesRegex(RuntimeError, "Yahoo Finance chart error: No data found"):
                adapter._fetch_chart("ZZZZTEST", "1d")

    def test_provider_redirects_are_blocked_and_not_followed(self):
        """Fixed-host transports must never follow redirects (SSRF guard).

        A loopback server that 302s must raise RedirectBlocked after a
        single request — a followed redirect would hit the target path.
        """
        import threading
        import urllib.request
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from app.http_guard import RedirectBlocked, open_no_redirect

        hits = []

        class Redirector(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                if self.path == "/start":
                    self.send_response(302)
                    self.send_header("Location", "/evil-target")
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"followed")

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Redirector)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}/start",
                headers={"User-Agent": "test"},
            )
            with self.assertRaises(RedirectBlocked) as caught:
                open_no_redirect(request, timeout=5)
            self.assertIn("redirect blocked", str(caught.exception))
            self.assertEqual(hits, ["/start"])
        finally:
            server.shutdown()
            server.server_close()

    def test_timeout_bounds_are_validated(self):
        with self.assertRaises(ValueError):
            YahooFinanceAdapter(timeout_seconds=0.1)


if __name__ == "__main__":
    unittest.main()
