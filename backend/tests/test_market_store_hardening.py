"""Store-boundary validation and reader-limit tests for market_store."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.market_data import DataStatus, MarketDataBatch, OHLCVBar
from app.market_store import get_audit_events, get_bars, get_data_lineage, get_market_overview, store_batch

NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


def _bar(days_ago=0, close=101.0):
    return OHLCVBar(
        timestamp=NOW - timedelta(days=days_ago), open=100, high=106, low=99,
        close=close, volume=1000,
    )


def _batch(bars, symbol="AAPL"):
    return MarketDataBatch(
        symbol=symbol, interval="1d", status=DataStatus.HISTORICAL,
        source="probe-source", retrieved_at=NOW, bars=bars,
    )


class StoreBatchHardeningTests(unittest.TestCase):
    def test_duplicate_timestamps_collapsed_and_counted_honestly(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(directory, "test.sqlite")}):
                batch = _batch([_bar(1), _bar(0)])
                batch.bars.append(_bar(1, close=105.0))  # post-construction mutation
                result = store_batch(batch)
                self.assertEqual(result["duplicate_timestamps"], 1)
                self.assertEqual(result["stored"], 2)
                history = get_bars("AAPL", "1d")
                self.assertEqual(history["count"], 2)
                self.assertEqual(history["bars"][0]["close"], 105.0)  # last wins
                self.assertRegex(result["provenance_digest"], r"^[0-9a-f]{64}$")

    def test_mutated_crossed_or_naive_bars_rejected_before_write(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(directory, "test.sqlite")}):
                crossed = _batch([_bar(0)])
                crossed.bars[0].high = 90.0  # bypasses model validation via mutation
                with self.assertRaises(ValueError):
                    store_batch(crossed)
                naive = _batch([_bar(0)])
                naive.bars[0].timestamp = datetime(2026, 12, 20)
                with self.assertRaises(ValueError):
                    store_batch(naive)
                infinite = _batch([_bar(0)])
                infinite.bars[0].close = float("inf")
                with self.assertRaises(ValueError):
                    store_batch(infinite)
                self.assertEqual(get_bars("AAPL", "1d")["count"], 0)

    def test_reader_limits_reject_bool_none_and_nonintegral(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(directory, "test.sqlite")}):
                store_batch(_batch([_bar(1), _bar(0)]))
                for bad in (True, None, 1.5, "abc"):
                    with self.assertRaises(ValueError, msg=repr(bad)):
                        get_bars("AAPL", "1d", bad)
                self.assertEqual(get_bars("AAPL", "1d", 1)["count"], 1)
                self.assertEqual(get_bars("AAPL", "1d", 10_000)["count"], 2)
                with self.assertRaises(ValueError):
                    get_audit_events(limit=None)
                with self.assertRaises(ValueError):
                    get_data_lineage("AAPL", "1d", limit=False)
                with self.assertRaises(ValueError):
                    get_market_overview(limit=2.5)


if __name__ == "__main__":
    unittest.main()
