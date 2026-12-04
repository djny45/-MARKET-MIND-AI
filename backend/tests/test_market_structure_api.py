import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


class MarketStructureAPITests(unittest.TestCase):
    def test_endpoint_returns_research_only_structure_features(self):
        client = TestClient(app)
        response = client.post("/api/research/market-structure", json={
            "high": [9, 10, 15, 11, 10, 16],
            "low": [8, 9, 10, 9, 8, 12],
            "close": [8.5, 9.5, 12, 10, 9, 15.5],
            "swing_length": 2,
        })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertTrue(payload["research_only"])
        self.assertFalse(payload["broker_execution"])
        self.assertEqual(payload["lookahead_policy"], "confirmed_pivots_only")
        self.assertIn("events", payload)
        self.assertIn("fair_value_gaps", payload)

    def test_endpoint_rejects_mismatched_arrays(self):
        client = TestClient(app)
        response = client.post("/api/research/market-structure", json={
            "high": [10, 11, 12],
            "low": [9, 10, 11, 12],
            "close": [9.5, 10.5, 11.5],
        })
        self.assertEqual(response.status_code, 422)
        errors = response.json()["detail"]
        self.assertIsInstance(errors, list)
        self.assertTrue(any("equal lengths" in item.get("msg", "") for item in errors))

    def test_endpoint_validates_schema_bounds(self):
        client = TestClient(app)
        response = client.post("/api/research/market-structure", json={
            "high": [10, 11, 12],
            "low": [9, 10, 11],
            "close": [9.5, 10.5, 11.5],
            "swing_length": 101,
        })
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
