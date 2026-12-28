"""Opt-in commodity futures OHLCV via the reverse-engineered Yahoo chart v8 contract."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.market_data import DataStatus, MarketDataBatch, OHLCVBar
from app.quant_research import capacity_calibration as cc
from app.quant_research import data as qd


def _batch(provider_symbol: str, n: int = 40) -> MarketDataBatch:
    base = datetime(2026, 12, 1, tzinfo=timezone.utc)
    bars = []
    for i in range(n):
        ts = base + timedelta(days=i)
        price = 70.0 + i * 0.15
        bars.append(OHLCVBar(timestamp=ts, open=price - 0.2, high=price + 0.4,
                             low=price - 0.5, close=price, volume=1000 + i))
    return MarketDataBatch(symbol=provider_symbol, provider_symbol=provider_symbol,
                           interval="1d", status=DataStatus.HISTORICAL,
                           source="yahoo-finance-chart", retrieved_at=base + timedelta(days=n + 1),
                           bars=bars)


class CommodityFuturesHistoryTests(unittest.TestCase):
    def test_all_five_mapped_contracts_preserve_symbol_units_and_multipliers(self):
        expected = (("WTI", "CL=F", 1000), ("BRENT", "BZ=F", 1000),
                    ("GOLD", "GC=F", 100), ("SILVER", "SI=F", 5000),
                    ("NATGAS", "NG=F", 10000))
        for symbol, provider_symbol, multiplier in expected:
            with patch("app.yahoo_finance_adapter.YahooFinanceAdapter.get_bars_sync",
                       return_value=_batch(provider_symbol)) as fetch:
                raw = qd.fetch_provider_history(market_group="commodities", symbol=symbol,
                                                interval="1d", limit=40)
            self.assertEqual(fetch.call_args.args, (provider_symbol, "1d", 40))
            ds = qd.normalize_historical_bars(raw, symbol=symbol, interval="1d", min_observations=30)
            self.assertEqual(ds["provenance"]["provider_source"], "yahoo-commodity-futures")
            self.assertEqual(ds["provenance"]["provider_symbols"], [provider_symbol])
            self.assertEqual(ds["provenance"]["currency"], "USD")
            self.assertEqual(ds["provenance"]["units"], "USD per futures contract unit")
            self.assertEqual(ds["provenance"]["status"], "HISTORICAL")
            meta = ds["provenance"]["contract_metadata"]
            self.assertEqual(meta["contract_multiplier"], multiplier)
            self.assertEqual(meta["volume_unit"], "contracts")
            self.assertEqual(ds["diagnostics"]["duplicate_observations"], 0)
            self.assertTrue(ds["diagnostics"]["ohlc_consistent"])
            self.assertIsNotNone(ds["retrieval_timestamp"])

    def test_unmapped_commodity_returns_explicit_unavailable(self):
        with self.assertRaises(qd.QuantDataUnavailable):
            qd.fetch_provider_history(market_group="commodities", symbol="COPPER",
                                      interval="1d", limit=40)

    def test_capacity_calibration_on_commodity_ohlcv_stays_uncalibrated(self):
        with patch("app.yahoo_finance_adapter.YahooFinanceAdapter.get_bars_sync",
                   return_value=_batch("CL=F")):
            ds = qd.load_verified_history(symbol="WTI", interval="1d", limit=40,
                                          min_observations=30, market_group="commodities",
                                          allow_provider_fetch=True)
        self.assertEqual(ds["data_origin"], "read_only_provider_fetch_no_db_write")
        cap = cc.calibrate_instrument(ds, symbol="WTI", n_boot=100, seed=42)
        self.assertEqual(cap["status"], "CALIBRATED_RESEARCH_ESTIMATE")
        self.assertEqual(cap["validation_status"], "UNVALIDATED_UNCALIBRATED_COEFFICIENTS")
        self.assertGreater(cap["observed"]["volume"]["average_daily_volume"], 0)
        self.assertIn("not executable", cap["capacity_disclaimer"])


    def test_missing_intervals_duplicates_and_provider_failure(self):
        from app.yahoo_finance_adapter import YahooFinanceAdapter

        gapped = _batch("GC=F", 40)
        gapped.bars = [b for b in gapped.bars if b.timestamp.day not in (5, 6, 7)]
        with patch.object(YahooFinanceAdapter, "get_bars_sync", return_value=gapped):
            ds = qd.load_verified_history(symbol="GOLD", interval="1d", limit=40,
                                          min_observations=30, market_group="commodities",
                                          allow_provider_fetch=True)
        self.assertGreaterEqual(ds["diagnostics"]["missing_candles"], 3)
        self.assertEqual(ds["diagnostics"]["duplicate_observations"], 0)
        payload = {"bars": [{
            "timestamp": ds["bars"][0]["timestamp"], "retrieved_at": ds["retrieval_timestamp"],
            "open": 100, "high": 102, "low": 99, "close": 101, "volume": 10,
            "status": "HISTORICAL", "source": "yahoo-commodity-futures",
            "currency": "USD", "unit": "USD per futures contract unit",
            "provider_symbol": "GC=F",
        } for _ in range(2)]}
        with self.assertRaises(qd.QuantDataUnavailable):
            qd.normalize_historical_bars(payload, symbol="GOLD", interval="1d", min_observations=2)
        with patch.object(YahooFinanceAdapter, "get_bars_sync", side_effect=RuntimeError("upstream 503")):
            with self.assertRaises(qd.QuantDataUnavailable):
                qd.load_verified_history(symbol="WTI", interval="1d", limit=40,
                                         min_observations=30, market_group="commodities",
                                         allow_provider_fetch=True)

    def test_read_only_fetch_never_writes_database(self):
        from unittest.mock import MagicMock
        with patch("app.market_store.store_batch", new=MagicMock(side_effect=AssertionError("no db writes"))), \
             patch("app.yahoo_finance_adapter.YahooFinanceAdapter.get_bars_sync",
                   return_value=_batch("CL=F")):
            ds = qd.load_verified_history(symbol="WTI", interval="1d", limit=40,
                                          min_observations=30, market_group="commodities",
                                          allow_provider_fetch=True)
        self.assertEqual(ds["data_origin"], "read_only_provider_fetch_no_db_write")


if __name__ == "__main__":
    unittest.main()
