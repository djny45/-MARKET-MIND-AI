import unittest
from fastapi.testclient import TestClient

from backend.app.main import app


class OrderFlowResearchAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)


    def test_live_feed_endpoint_reports_unavailable_without_connection(self):
        response = self.client.get("/api/research/orderflow/live?symbol=BTCUSDT")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "unavailable")
        self.assertEqual(payload["trade_count"], 0)
        self.assertEqual(payload["trades"], [])
        self.assertTrue(payload["research_only"])
        self.assertFalse(payload["broker_execution"])

    def test_live_feed_status_never_claims_connection_when_disabled(self):
        response = self.client.get("/api/research/orderflow/live/status")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload["connected"])
        self.assertEqual(payload["status"], "unavailable")

    def test_footprint_endpoint_returns_supplied_trade_aggregation(self):
        response = self.client.post(
            "/api/research/orderflow/footprint",
            json={
                "price_tick": 0.5,
                "bucket_seconds": 60,
                "trades": [
                    {"timestamp": "2026-12-01T10:00:01Z", "price": 100.0, "quantity": 2.0, "aggressor_side": "buy"},
                    {"timestamp": "2026-12-01T10:00:02Z", "price": 100.0, "quantity": 1.0, "aggressor_side": "sell"},
                ],
            },
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["summary"]["delta"], 1.0)
        self.assertTrue(payload["research_only"])
        self.assertFalse(payload["broker_execution"])

    def test_footprint_endpoint_rejects_missing_aggressor_side(self):
        response = self.client.post(
            "/api/research/orderflow/footprint",
            json={
                "price_tick": 1,
                "trades": [
                    {"timestamp": "2026-12-01T10:00:01Z", "price": 100.0, "quantity": 2.0}
                ],
            },
        )
        self.assertEqual(response.status_code, 400)

    def test_order_book_endpoint_returns_depth_imbalance(self):
        response = self.client.post(
            "/api/research/orderflow/book-imbalance",
            json={
                "bids": [[100.0, 8.0], [99.5, 4.0]],
                "asks": [[100.5, 6.0], [101.0, 2.0]],
                "depth_levels": 2,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertAlmostEqual(response.json()["imbalance"], 0.2)

    def test_order_book_endpoint_rejects_crossed_book(self):
        response = self.client.post(
            "/api/research/orderflow/book-imbalance",
            json={"bids": [[101.0, 2.0]], "asks": [[100.5, 3.0]]},
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
