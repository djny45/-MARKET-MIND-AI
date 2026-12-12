"""Route-registration regression tests for the catalog_routes extraction.

/api/markets, /api/system/capabilities, /api/instruments,
/api/instrument-master and /api/instrument-master/identifiers moved from
main.py into catalog_routes.py without changing paths, request/response
shapes, status codes, operation IDs, or validation/error mapping.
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
    ("/api/markets", "GET"): "markets_api_markets_get",
    ("/api/system/capabilities", "GET"): "capabilities_api_system_capabilities_get",
    ("/api/instruments", "GET"): "instruments_api_instruments_get",
    ("/api/instrument-master", "GET"): "instrument_master_api_instrument_master_get",
    ("/api/instrument-master/identifiers", "POST"): "add_provider_identifier_api_instrument_master_identifiers_post",
}


class CatalogRoutesRegistrationTests(unittest.TestCase):
    def test_routes_registered_exactly_once_with_preserved_operation_ids(self):
        openapi_paths = app.openapi()["paths"]
        for (path, method), operation_id in EXPECTED.items():
            matches = _routes_for(path, method)
            self.assertEqual(len(matches), 1, f"{method} {path} registered {len(matches)} times")
            self.assertEqual(openapi_paths[path][method.lower()]["operationId"], operation_id)

    def test_instruments_rejects_invalid_market_group_via_http(self):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/api/instruments?market_group=mars")
        self.assertEqual(response.status_code, 400)

    def test_instruments_rejects_out_of_range_limit_via_http(self):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/api/instruments?limit=101")
        self.assertEqual(response.status_code, 400)

    def test_markets_endpoint_via_http(self):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/api/markets")
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
