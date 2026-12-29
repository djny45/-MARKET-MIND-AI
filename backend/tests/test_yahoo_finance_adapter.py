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

def hourly_chart_payload(start: datetime, count: int, *, omit_indices=(), duplicate_index=None):
    stamps = [int(start.timestamp() + index * 3600) for index in range(count)]
    if duplicate_index is not None:
        stamps[duplicate_index] = stamps[duplicate_index - 1]
    values = [100.0 + index for index in range(count)]
    keep = [index for index in range(count) if index not in omit_indices]
    return {
        "chart": {
            "error": None,
            "result": [{
                "timestamp": [stamps[index] for index in keep],
                "indicators": {"quote": [{
                    "open": [values[index] for index in keep],
                    "high": [values[index] + 3 for index in keep],
                    "low": [values[index] - 2 for index in keep],
                    "close": [values[index] + 1 for index in keep],
                    "volume": [10.0 * (index + 1) for index in keep],
                }]},
            }],
        },
    }


class YahooFinanceAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_malformed_rows_are_skipped_not_fatal(self):
        payload = chart_payload()
        result = payload["chart"]["result"][0]
        result["timestamp"] = ["abc", 1767312000, 1e30, True]
        quote = result["indicators"]["quote"][0]
        for key in ("open", "high", "low", "close", "volume"):
            quote[key] = [100.0, 101.0, 102.0, True]
        quote["close"][3] = True
        adapter = YahooFinanceAdapter()
        with patch.object(adapter, "_fetch_chart", return_value=payload):
            batch = await adapter.get_bars("aapl", "1d", 10)
        self.assertEqual(len(batch.bars), 1)
        self.assertEqual(batch.bars[0].close, 101.0)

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


    async def test_4h_aggregation_uses_complete_utc_aligned_buckets_and_ohlcv_rules(self):
        start = datetime(2026, 1, 1, 0, tzinfo=timezone.utc)
        adapter = YahooFinanceAdapter()
        with patch.object(adapter, "_fetch_chart", return_value=hourly_chart_payload(start, 8)):
            batch = await adapter.get_bars("AAPL", "4h", 10)
        self.assertEqual(batch.interval, "4h")
        self.assertEqual(batch.status, DataStatus.HISTORICAL)
        self.assertEqual(batch.source, "yahoo-finance-chart")
        self.assertEqual([bar.timestamp for bar in batch.bars], [
            datetime(2026, 1, 1, 0, tzinfo=timezone.utc),
            datetime(2026, 1, 1, 4, tzinfo=timezone.utc),
        ])
        first = batch.bars[0]
        self.assertEqual(first.open, 100.0)
        self.assertEqual(first.high, 106.0)
        self.assertEqual(first.low, 98.0)
        self.assertEqual(first.close, 104.0)
        self.assertEqual(first.volume, 100.0)

    async def test_4h_aggregation_drops_incomplete_buckets_without_filling_gaps(self):
        start = datetime(2026, 1, 1, 0, tzinfo=timezone.utc)
        adapter = YahooFinanceAdapter()
        payload = hourly_chart_payload(start, 8, omit_indices={2})
        with patch.object(adapter, "_fetch_chart", return_value=payload):
            batch = await adapter.get_bars("AAPL", "4h", 10)
        self.assertEqual(len(batch.bars), 1)
        self.assertEqual(batch.bars[0].timestamp, datetime(2026, 1, 1, 4, tzinfo=timezone.utc))

    async def test_4h_aggregation_rejects_duplicate_hourly_timestamps(self):
        start = datetime(2026, 1, 1, 0, tzinfo=timezone.utc)
        adapter = YahooFinanceAdapter()
        payload = hourly_chart_payload(start, 4, duplicate_index=2)
        with patch.object(adapter, "_fetch_chart", return_value=payload):
            with self.assertRaisesRegex(ValueError, "duplicate hourly timestamps"):
                await adapter.get_bars("AAPL", "4h", 10)

    async def test_4h_aggregation_respects_utc_midnight_bucket_boundary(self):
        start = datetime(2025, 12, 31, 20, tzinfo=timezone.utc)
        adapter = YahooFinanceAdapter()
        with patch.object(adapter, "_fetch_chart", return_value=hourly_chart_payload(start, 8)):
            batch = await adapter.get_bars("AAPL", "4h", 10)
        self.assertEqual([bar.timestamp for bar in batch.bars], [
            datetime(2025, 12, 31, 20, tzinfo=timezone.utc),
            datetime(2026, 1, 1, 0, tzinfo=timezone.utc),
        ])
        self.assertTrue(all(bar.timestamp.utcoffset().total_seconds() == 0 for bar in batch.bars))

    async def test_4h_batch_retrieval_timestamp_is_aware_and_not_before_bars(self):
        start = datetime(2026, 1, 1, 0, tzinfo=timezone.utc)
        adapter = YahooFinanceAdapter()
        with patch.object(adapter, "_fetch_chart", return_value=hourly_chart_payload(start, 4)):
            batch = await adapter.get_bars("AAPL", "4h", 10)
        self.assertIsNotNone(batch.retrieved_at.tzinfo)
        self.assertGreaterEqual(batch.retrieved_at, batch.bars[-1].timestamp)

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

    async def test_rejects_unsupported_interval_without_fetching(self):
        # 4h is supported at adapter level via UTC aggregation of 1h bars
        # (see test_yahoo_four_hour_* in test_market_store); genuinely
        # unsupported intervals are still rejected before any fetch.
        adapter = YahooFinanceAdapter()
        with patch.object(adapter, "_fetch_chart") as fetch:
            with self.assertRaisesRegex(ValueError, "interval must be one of"):
                await adapter.get_bars("AAPL", "5m", 100)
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
