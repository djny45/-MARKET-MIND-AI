"""Masked credential-status tests: presence is reported, secrets never are."""
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("MARKET_MIND_DB", tempfile.mkdtemp() + "/integration-status.db")

from app.integration_status import integration_status

ALL_KEYS = (
    "EXOCHART_API_KEY", "EXOCHARTS_API_KEY",
    "MARKETLAB_API_KEY", "MARKET_LAB_API_KEY", "MARKETLAB_MMT_API_KEY",
)


class IntegrationStatusTests(unittest.TestCase):
    def status_with(self, **overrides):
        empty = {key: "" for key in ALL_KEYS}
        empty.update(overrides)
        with patch.dict(os.environ, empty):
            return integration_status()

    def test_no_credentials_reports_not_configured(self):
        row = self.status_with()
        self.assertEqual(row["status"], "ok")
        self.assertEqual(row["mode"], "credential_presence_only")
        self.assertEqual(row["count"], 2)
        self.assertEqual(row["configured_count"], 0)
        self.assertFalse(row["secret_values_exposed"])
        for item in row["integrations"]:
            self.assertEqual(item["status"], "not_configured")
            self.assertFalse(item["credential_configured"])
            self.assertFalse(item["connection_verified"])

    def test_response_shape_is_stable_for_consumers(self):
        row = self.status_with()
        self.assertEqual(
            set(row),
            {"status", "mode", "integrations", "configured_count", "count",
             "secret_values_exposed", "note"},
        )
        for item in row["integrations"]:
            self.assertEqual(
                set(item),
                {"name", "label", "env_vars", "purpose", "boundary",
                 "credential_configured", "status", "connection_verified"},
            )

    def test_presence_is_a_boolean_not_a_value(self):
        secret = "exo-super-secret-value"
        row = self.status_with(EXOCHART_API_KEY=secret)
        exo = next(item for item in row["integrations"] if item["name"] == "exocharts")
        self.assertTrue(exo["credential_configured"])
        self.assertEqual(exo["status"], "configured")
        self.assertFalse(exo["connection_verified"])
        self.assertEqual(row["configured_count"], 1)
        self.assertNotIn(secret, str(row))

    def test_alias_keys_are_supported(self):
        row = self.status_with(EXOCHARTS_API_KEY="a", MARKETLAB_MMT_API_KEY="b")
        self.assertEqual(row["configured_count"], 2)

    def test_route_returns_no_secret(self):
        from fastapi.testclient import TestClient
        from app.main import app

        secret = "marketlab-secret-value"
        with patch.dict(os.environ, {key: "" for key in ALL_KEYS} | {
            "MARKETLAB_API_KEY": secret,
        }):
            response = TestClient(app).get("/api/integrations/status")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertNotIn(secret, response.text)
        marketlab = next(
            item for item in body["integrations"] if item["name"] == "marketlab"
        )
        self.assertTrue(marketlab["credential_configured"])
        self.assertIn("Secret values", body["note"])


if __name__ == "__main__":
    unittest.main()
