"""Offline contract tests for the EIA daily crude spot adapter."""
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from app.market_data import DataStatus
from app.provider_adapters import ADAPTERS, ProviderError, adapter_manifest, quotes_for_instruments
from app.eia_commodities import EiaSpotPriceAdapter

class EiaSpotPriceAdapterTests(unittest.TestCase):
    def setUp(self):
        self.adapter=EiaSpotPriceAdapter()
        self.now=datetime.now(timezone.utc)

    def test_missing_key_fails_closed_without_transport(self):
        with patch.dict(os.environ,{},clear=True), patch.object(
            self.adapter,"_get_json",side_effect=AssertionError("must not fetch")
        ):
            quote=self.adapter.fetch_quote(symbol="WTI",name="WTI Cushing")
        self.assertEqual(quote.status,DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("EIA_API_KEY",quote.reason)

    def test_wti_daily_value_is_historical_with_event_date_and_units(self):
        payload={"response":{"data":[{
            "series":"RWTC","period":"2026-12-17","value":"83.67"
        }]}}
        with patch.dict(os.environ,{"EIA_API_KEY":"unit-test-secret"}), patch.object(
            self.adapter,"_get_json",return_value=payload
        ) as fetch:
            quote=self.adapter.fetch_quote(symbol="WTI",name="WTI Cushing")
        self.assertEqual(fetch.call_args.args,("RWTC","unit-test-secret"))
        self.assertEqual(quote.status,DataStatus.HISTORICAL)
        self.assertEqual(quote.last,83.67)
        self.assertEqual(quote.timestamp,datetime(2026,12,17,tzinfo=timezone.utc))
        self.assertEqual(quote.price_unit,"USD per barrel")
        self.assertEqual(quote.quote_type,"close")
        self.assertIsNone(quote.bid)
        self.assertIsNone(quote.ask)

    def test_brent_uses_its_own_series(self):
        payload={"response":{"data":[{
            "series":"RBRTE","period":"2026-12-17","value":92.59
        }]}}
        with patch.dict(os.environ,{"EIA_API_KEY":"unit-test-secret"}), patch.object(
            self.adapter,"_get_json",return_value=payload
        ) as fetch:
            quote=self.adapter.fetch_quote(symbol="BRENT",name="Europe Brent")
        self.assertEqual(fetch.call_args.args[0],"RBRTE")
        self.assertEqual(quote.last,92.59)
        self.assertIn("Brent",quote.benchmark)

    def test_unknown_and_mcx_symbols_never_fetch(self):
        with patch.dict(os.environ,{"EIA_API_KEY":"unit-test-secret"}), patch.object(
            self.adapter,"_get_json",side_effect=AssertionError("unsupported mapping fetched")
        ):
            for symbol in ("XAUUSD","XAGUSD","MCXGOLD","MCXSILVER","MCXCRUDE"):
                quote=self.adapter.fetch_quote(symbol=symbol,name=symbol)
                self.assertEqual(quote.status,DataStatus.UNAVAILABLE)
                self.assertIsNone(quote.last)

    def test_malformed_or_wrong_series_is_unavailable(self):
        cases=[
            {"response":{"data":[]}},
            {"response":{"data":[{"series":"RBRTE","period":"2026-12-17","value":"83.0"}]}},
            {"response":{"data":[{"series":"RWTC","period":"bad-date","value":"83.0"}]}},
            {"response":{"data":[{"series":"RWTC","period":"2026-12-17","value":"NaN"}]}},
        ]
        with patch.dict(os.environ,{"EIA_API_KEY":"unit-test-secret"}):
            for payload in cases:
                with self.subTest(payload=payload),patch.object(self.adapter,"_get_json",return_value=payload):
                    quote=self.adapter.fetch_quote(symbol="WTI",name="WTI Cushing")
                    self.assertEqual(quote.status,DataStatus.UNAVAILABLE)
                    self.assertIsNone(quote.last)

    def test_normalized_pipeline_preserves_provider_units_when_metadata_missing(self):
        payload={"response":{"data":[{
            "series":"RWTC","period":"2026-12-17","value":"83.67"
        }]}}
        # quotes_for_instruments() fetches through the registered adapter,
        # not through the standalone self.adapter instance used by the direct
        # contract tests. Patch the registry transport to keep this offline.
        with patch.dict(os.environ,{"EIA_API_KEY":"unit-test-secret"}), patch.object(
            ADAPTERS["commodities"],"_get_json",return_value=payload
        ):
            quote=quotes_for_instruments([{
                "symbol":"WTI","name":"WTI Crude Oil Reference",
                "market_group":"commodities","market":"commodities",
                "venue":"EIA daily spot","currency":"USD",
            }])[0]
        self.assertEqual(quote.status,DataStatus.HISTORICAL)
        self.assertEqual(quote.price_unit,"USD per barrel")
        self.assertEqual(quote.benchmark,"WTI Cushing daily spot")

    def test_normalized_pipeline_fails_closed_when_registry_fetch_fails(self):
        instrument=[{
            "symbol":"WTI","name":"WTI Crude Oil Reference",
            "market_group":"commodities","market":"commodities",
            "venue":"EIA daily spot","currency":"USD",
        }]
        with patch.dict(os.environ,{"EIA_API_KEY":"unit-test-secret"}), patch.object(
            ADAPTERS["commodities"],"_get_json",
            side_effect=ProviderError("eia-daily-crude-spot returned HTTP 503"),
        ):
            quote=quotes_for_instruments(instrument)[0]
        self.assertEqual(quote.status,DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("HTTP 503",quote.reason)
        self.assertNotIn("unit-test-secret",quote.reason)

    def test_normalized_pipeline_fails_closed_without_api_key(self):
        instrument=[{
            "symbol":"BRENT","name":"Europe Brent Reference",
            "market_group":"commodities","market":"commodities",
            "venue":"EIA daily spot","currency":"USD",
        }]
        with patch.dict(os.environ,{},clear=True), patch.object(
            ADAPTERS["commodities"],"_get_json",side_effect=AssertionError("must not fetch")
        ):
            quote=quotes_for_instruments(instrument)[0]
        self.assertEqual(quote.status,DataStatus.UNAVAILABLE)
        self.assertIsNone(quote.last)
        self.assertIn("EIA_API_KEY",quote.reason)

    def test_registry_and_manifest_use_eia_for_commodities(self):
        self.assertEqual(ADAPTERS["commodities"].capability.name,"eia-daily-crude-spot")
        manifest=adapter_manifest()
        commodity=next(x for x in manifest["adapters"] if x["market_group"]=="commodities")
        self.assertEqual(commodity["name"],"eia-daily-crude-spot")
        self.assertTrue(commodity["credentials_required"])
        self.assertFalse(manifest["credentials_exposed"])

if __name__=="__main__":
    unittest.main()
