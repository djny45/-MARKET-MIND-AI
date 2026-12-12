import unittest

from app.instruments import search_instruments


class InstrumentSearchTests(unittest.TestCase):
    def test_symbol_search(self):
        result = search_instruments("AAPL")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["instruments"][0]["symbol"], "AAPL")
        self.assertFalse(result["quotes_included"])

    def test_asset_class_filter(self):
        result = search_instruments("", market="digital_assets")
        self.assertTrue(all(x["market"] == "digital_assets" for x in result["instruments"]))

    def test_name_search(self):
        result = search_instruments("Reliance")
        self.assertEqual(result["instruments"][0]["symbol"], "RELIANCE")

    def test_empty_query_limited(self):
        result = search_instruments("", limit=3)
        self.assertEqual(result["count"], 3)

    def test_four_market_groups_have_reference_instruments(self):
        expected = {"india": "RELIANCE", "us": "AAPL", "crypto": "BTCUSD", "forex": "EURUSD", "commodities": "XAUUSD"}
        for group, symbol in expected.items():
            with self.subTest(group=group):
                result = search_instruments("", market_group=group)
                self.assertIn(symbol, [item["symbol"] for item in result["instruments"]])
                self.assertTrue(all(item["market_group"] == group for item in result["instruments"]))

    def test_instruments_have_stable_reference_metadata(self):
        result = search_instruments("USDINR")
        item = result["instruments"][0]
        self.assertEqual(item["instrument_id"], "forex:otc:USDINR")
        self.assertEqual(item["instrument_type"], "spot_fx")
        self.assertEqual(item["metadata_status"], "reference_only")
        self.assertFalse(item["quotes_included"])

    def test_commodity_instruments_expose_benchmark_and_units(self):
        result = search_instruments("", market_group="commodities")
        by_symbol = {item["symbol"]: item for item in result["instruments"]}
        for symbol in ("XAUUSD", "XAGUSD", "WTI", "BRENT"):
            self.assertIn(symbol, by_symbol)
            self.assertTrue(by_symbol[symbol].get("price_unit"))
            self.assertTrue(by_symbol[symbol].get("benchmark"))

    def test_all_seven_commodity_references_keep_distinct_contract_identity(self):
        result = search_instruments("", market_group="commodities", limit=100)
        by_symbol = {item["symbol"]: item for item in result["instruments"]}
        expected = {
            "XAUUSD": ("spot_metal", "USD per troy ounce"),
            "XAGUSD": ("spot_metal", "USD per troy ounce"),
            "MCXGOLD": ("future", "INR per 10 grams"),
            "MCXSILVER": ("future", "INR per kilogram"),
            "MCXCRUDE": ("future", "INR per barrel"),
            "WTI": ("commodity_reference", "USD per barrel"),
            "BRENT": ("commodity_reference", "USD per barrel"),
        }
        self.assertEqual(set(expected), set(by_symbol) & set(expected))
        for symbol, (instrument_type, price_unit) in expected.items():
            with self.subTest(symbol=symbol):
                item = by_symbol[symbol]
                self.assertEqual(item["instrument_type"], instrument_type)
                self.assertEqual(item["price_unit"], price_unit)
                self.assertEqual(item["metadata_status"], "reference_only")
                self.assertFalse(item["quotes_included"])
                if instrument_type in {"future", "commodity_future"}:
                    self.assertIn("contract month required", item["benchmark"])
                elif instrument_type == "commodity_reference":
                    self.assertIn("reference series", item["benchmark"])
                    self.assertIn("not an exchange-traded futures contract", item["contract_class"])
                else:
                    self.assertIn("spot", item["benchmark"])

    def test_query_can_match_venue(self):
        result = search_instruments("NASDAQ", market_group="us")
        self.assertTrue(result["instruments"])
        self.assertTrue(all("NASDAQ" in item["venue"] for item in result["instruments"]))

    def test_invalid_market_group_is_empty_at_catalogue_layer(self):
        self.assertEqual(search_instruments("", market_group="unknown")["count"], 0)


if __name__ == "__main__":
    unittest.main()
