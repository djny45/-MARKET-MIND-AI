"""Tests for keyless public macro series backups (offline, fixture-backed)."""
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("MARKET_MIND_DB", tempfile.mkdtemp() + "/macro-backups.db")

from fastapi.testclient import TestClient
from app.macro_backups import imf_series, treasury_series, world_bank_series

WORLD_BANK = [
    {"page": 1, "pages": 1, "per_page": 2, "total": 2},
    [
        {"date": "2024", "value": 29298013000000, "unit": "",
         "indicator": {"value": "GDP (current US$)"}, "country": {"value": "United States"}},
        {"date": "2023", "value": 27336070000000, "unit": "",
         "indicator": {"value": "GDP (current US$)"}, "country": {"value": "United States"}},
    ],
]

IMF = {"values": {"NGDP_RPCH": {"USA": {"2024": 2.8, "2023": 2.5, "2022": None}}}}

TREASURY = {"data": [
    {"record_date": "2026-11-30", "avg_interest_rate_amt": "4.101",
     "security_desc": "Treasury Bills", "security_type_desc": "Marketable"},
    {"record_date": "2026-10-31", "avg_interest_rate_amt": "4.055",
     "security_desc": "Treasury Notes", "security_type_desc": "Marketable"},
]}


class WorldBankTests(unittest.TestCase):
    def test_series_keeps_period_labels_and_does_not_invent_timestamps(self):
        with patch("app.macro_backups._get_json", return_value=WORLD_BANK):
            row = world_bank_series("US", "NY.GDP.MKTP.CD", 5)
        self.assertEqual(row["status"], "historical")
        self.assertEqual(row["source"], "worldbank-public")
        self.assertEqual(row["count"], 2)
        self.assertEqual(row["observations"][0]["period"], "2024")
        self.assertIsNone(row["event_time"])
        self.assertIn("period", row["note"])

    def test_empty_series_is_unavailable(self):
        with patch("app.macro_backups._get_json", return_value=[{}, []]):
            row = world_bank_series()
        self.assertEqual(row["status"], "unavailable")
        self.assertTrue(row["reason"])

    def test_invalid_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            world_bank_series("U", "NY.GDP.MKTP.CD", 2)
        with self.assertRaises(ValueError):
            world_bank_series("US", "NY.GDP.MKTP.CD", 0)


class ImfTests(unittest.TestCase):
    def test_series_skips_null_values_and_sorts_recent_first(self):
        with patch("app.macro_backups._get_json", return_value=IMF):
            row = imf_series("USA", "NGDP_RPCH", 5)
        self.assertEqual(row["status"], "historical")
        self.assertEqual(row["source"], "imf-public")
        self.assertEqual([item["period"] for item in row["observations"]], ["2024", "2023"])
        self.assertIn("projections", row["note"])

    def test_missing_country_is_unavailable(self):
        with patch("app.macro_backups._get_json", return_value=IMF):
            row = imf_series("GBR", "NGDP_RPCH")
        self.assertEqual(row["status"], "unavailable")


class TreasuryTests(unittest.TestCase):
    def test_interest_rates_keep_record_date_and_unit(self):
        with patch("app.macro_backups._get_json", return_value=TREASURY):
            row = treasury_series(5)
        self.assertEqual(row["status"], "historical")
        self.assertEqual(row["source"], "treasury-fiscal")
        self.assertEqual(row["observations"][0]["period"], "2026-11-30")
        self.assertEqual(row["observations"][0]["unit"], "percent")
        self.assertEqual(row["observations"][0]["security"], "Treasury Bills")

    def test_limit_is_bounded(self):
        with self.assertRaises(ValueError):
            treasury_series(101)


class MacroApiTests(unittest.TestCase):
    def setUp(self):
        from app.main import app

        self.client = TestClient(app)

    def test_worldbank_route(self):
        with patch("app.macro_backups._get_json", return_value=WORLD_BANK):
            response = self.client.get(
                "/api/intelligence/macro/backup",
                params={"source": "worldbank", "country": "US",
                        "indicator": "NY.GDP.MKTP.CD", "limit": 5},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["source"], "worldbank-public")

    def test_imf_route(self):
        with patch("app.macro_backups._get_json", return_value=IMF):
            response = self.client.get(
                "/api/intelligence/macro/backup",
                params={"source": "imf", "country": "USA", "indicator": "NGDP_RPCH"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["source"], "imf-public")

    def test_treasury_route(self):
        with patch("app.macro_backups._get_json", return_value=TREASURY):
            response = self.client.get(
                "/api/intelligence/macro/backup", params={"source": "treasury"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["source"], "treasury-fiscal")

    def test_unknown_source_is_400(self):
        response = self.client.get(
            "/api/intelligence/macro/backup", params={"source": "nope"}
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
