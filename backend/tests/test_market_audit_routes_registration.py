"""Route-registration regression tests for the market_audit_routes extraction.

GET /api/audit/events moved from main.py into market_audit_routes.py
without changing its path, query parameters, response shape, status
codes, operation ID, or validation behaviour.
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


class MarketAuditRoutesRegistrationTests(unittest.TestCase):
    def test_route_registered_exactly_once_with_preserved_operation_id(self):
        matches = _routes_for("/api/audit/events", "GET")
        self.assertEqual(len(matches), 1, f"GET /api/audit/events registered {len(matches)} times")
        operation_id = app.openapi()["paths"]["/api/audit/events"]["get"]["operationId"]
        self.assertEqual(operation_id, "audit_events_api_audit_events_get")

    def test_invalid_interval_rejected_via_http(self):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/api/audit/events?interval=5m")
        self.assertEqual(response.status_code, 400)

    def test_invalid_limit_rejected_via_http(self):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/api/audit/events?limit=501")
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
