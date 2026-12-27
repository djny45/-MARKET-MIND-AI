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
    def test_mapped_contracts_preserve_provider_symbol_and_units(self):
        for symbol, provider_symbol in (("WTI", "CL=F"), ("BRENT", "BZ=F"),
                                        ("GOLD", "GC=F"), ("GC=F", "GC=F")):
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


if __name__ == "__main__":
    unittest.main()
