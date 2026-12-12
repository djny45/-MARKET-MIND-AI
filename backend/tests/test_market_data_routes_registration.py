"""Route-registration regression tests for the market_data_routes extraction.

/api/market-data/validate, /overview and /lineage moved from main.py into
market_data_routes.py without changing paths, request/response shapes,
status codes, operation IDs, or validation behaviour.
"""
import unittest

from fastapi.testclient import TestClient

from app.main import app


def _all_routes():
    flattened = []
    for route in app.routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            flattened.extend(original.routes)
        else:
            flattened.append(route)
    return flattened


def _routes_for(path: str, method: str):
    return [
        route for route in _all_routes()
        if getattr(route, "path", None) == path and method in (route.methods or set())
    ]


EXPECTED = {
    ("/api/market-data/validate", "POST"): "validate_market_data_api_market_data_validate_post",
    ("/api/market-data/overview", "GET"): "market_data_overview_api_market_data_overview_get",
    ("/api/market-data/lineage", "GET"): "market_data_lineage_api_market_data_lineage_get",
}


class MarketDataRoutesRegistrationTests(unittest.TestCase):
    def test_routes_registered_exactly_once_with_preserved_operation_ids(self):
        openapi_paths = app.openapi()["paths"]
        for (path, method), operation_id in EXPECTED.items():
            matches = _routes_for(path, method)
            self.assertEqual(len(matches), 1, f"{method} {path} registered {len(matches)} times")
            self.assertEqual(openapi_paths[path][method.lower()]["operationId"], operation_id)

    def test_validate_endpoint_via_http(self):
        with TestClient(app) as client:
            response = client.post("/api/market-data/validate", json={
                "payload": {
                    "symbol": "BTCUSD",
                    "interval": "1d",
                    "status": "historical",
                    "source": "provider-x",
                    "retrieved_at": "2026-01-02T00:00:00Z",
                    "bars": [{
                        "timestamp": "2026-01-01T00:00:00Z",
                        "open": 10, "high": 12, "low": 9, "close": 11, "volume": 100,
                    }],
                }
            })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["valid"])

    def test_overview_rejects_out_of_range_limit(self):
        with TestClient(app) as client:
            response = client.get("/api/market-data/overview?limit=501")
        self.assertEqual(response.status_code, 400)

    def test_lineage_rejects_unsupported_interval(self):
        with TestClient(app) as client:
            response = client.get("/api/market-data/lineage?symbol=BTCUSD&interval=5m")
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
