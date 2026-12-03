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
        for args in [("", "1d", 5), ("AAPL", "5m", 5), ("AAPL", "1d", 0), ("AAPL", "1d", 5001)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                await adapter.get_bars(*args)

    async def test_empty_provider_result_raises_clear_error(self):
        adapter = YahooFinanceAdapter()
        payload = {"chart": {"error": None, "result": [{"timestamp": [], "indicators": {"quote": [{}]}}]}}
        with patch.object(adapter, "_fetch_chart", return_value=payload):
            with self.assertRaisesRegex(ValueError, "No OHLCV bars"):
                await adapter.get_bars("AAPL")

    async def test_four_hour_bars_require_four_aligned_hourly_observations(self):
        from app.yahoo_finance_adapter import _aggregate_four_hour
        from app.market_data import OHLCVBar
        start = datetime(2026, 12, 1, 0, tzinfo=timezone.utc)
        rows = [
            OHLCVBar(timestamp=start.replace(hour=hour), open=100 + hour,
                     high=105 + hour, low=98 + hour, close=103 + hour, volume=10)
            for hour in range(4)
        ]
        aggregated = _aggregate_four_hour(rows)
        self.assertEqual(len(aggregated), 1)
        self.assertEqual(aggregated[0].timestamp, start)
        self.assertEqual(aggregated[0].open, 100)
        self.assertEqual(aggregated[0].high, 108)
        self.assertEqual(aggregated[0].low, 98)
        self.assertEqual(aggregated[0].close, 106)
        self.assertEqual(aggregated[0].volume, 40)
        self.assertEqual(_aggregate_four_hour(rows[:3]), [])

    async def test_four_hour_batch_uses_aggregated_interval_not_raw_hourly(self):
        from app.yahoo_finance_adapter import _aggregate_four_hour
        from app.market_data import OHLCVBar
        start = datetime(2026, 12, 1, 0, tzinfo=timezone.utc)
        rows = [OHLCVBar(timestamp=start.replace(hour=h), open=10+h, high=12+h,
                         low=9+h, close=11+h, volume=100) for h in range(4)]
        batch_bars = _aggregate_four_hour(rows)
        self.assertEqual(len(batch_bars), 1)
        self.assertEqual(batch_bars[0].open, 10)
        self.assertEqual(batch_bars[0].high, 15)
        self.assertEqual(batch_bars[0].low, 9)
        self.assertEqual(batch_bars[0].close, 14)
        self.assertEqual(batch_bars[0].volume, 400)
        self.assertEqual(_aggregate_four_hour(rows[:3]), [])

    def test_timeout_bounds_are_validated(self):
        with self.assertRaises(ValueError):
            YahooFinanceAdapter(timeout_seconds=0.1)


if __name__ == "__main__":
    unittest.main()
