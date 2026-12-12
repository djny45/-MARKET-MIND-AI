"""Route-registration regression tests for the operational router extraction.

/api/health and /api/ready moved from main.py into operational_routes.py
without changing paths, response shapes, status codes, operation IDs, or
fail-closed behaviour. These tests pin exactly that contract.
"""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


def _all_routes():
    """Flatten app routes, expanding lazily-included routers (Starlette >=0.4x
    represents include_router entries as _IncludedRouter wrappers)."""
    flattened = []
    for route in app.routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            flattened.extend(original.routes)
        else:
            flattened.append(route)
    return flattened


def _routes_for(path: str):
    return [
        route for route in _all_routes()
        if getattr(route, "path", None) == path and "GET" in (route.methods or set())
    ]


class OperationalRoutesRegistrationTests(unittest.TestCase):
    def test_health_and_ready_registered_exactly_once(self):
        for path in ("/api/health", "/api/ready"):
            matches = _routes_for(path)
            self.assertEqual(len(matches), 1, f"{path} registered {len(matches)} times")

    def test_operation_ids_preserved_and_unique(self):
        # operation_id is materialized during OpenAPI generation, not on
        # the route objects themselves.
        paths = app.openapi()["paths"]
        self.assertEqual(paths["/api/health"]["get"]["operationId"], "health_api_health_get")
        self.assertEqual(paths["/api/ready"]["get"]["operationId"], "readiness_api_ready_get")
        all_ids = [
            operation["operationId"]
            for path_item in paths.values()
            for operation in path_item.values()
            if isinstance(operation, dict) and "operationId" in operation
        ]
        duplicates = {oid for oid in all_ids if all_ids.count(oid) > 1}
        # Pre-existing stacked-alias duplicates in terminal_routes are a
        # known tracked issue; the extracted routes must not add new ones.
        self.assertNotIn("health_api_health_get", duplicates)
        self.assertNotIn("readiness_api_ready_get", duplicates)

    def test_health_response_shape_unchanged(self):
        with TestClient(app) as client:
            response = client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "status": "ok",
                "service": "market-mind-ai",
                "mode": "research-only",
                "paper_trading": False,
                "broker_execution": False,
            },
        )

    def test_ready_fails_closed_when_storage_not_ready(self):
        with patch(
            "app.operational_routes.market_store.database_readiness",
            return_value={"status": "ready"},
        ), patch(
            "app.operational_routes.market_store.storage_headroom",
            return_value={"status": "critical"},
        ):
            with TestClient(app) as client:
                response = client.get("/api/ready")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["status"], "not_ready")

    def test_nodes_and_brokers_status_registered_with_preserved_operation_ids(self):
        for path, operation_id in (
            ("/api/nodes", "nodes_api_nodes_get"),
            ("/api/brokers/status", "broker_connection_status_api_brokers_status_get"),
        ):
            matches = _routes_for(path)
            self.assertEqual(len(matches), 1, f"{path} registered {len(matches)} times")
            self.assertEqual(
                app.openapi()["paths"][path]["get"]["operationId"], operation_id,
            )

    def test_brokers_status_shape_unchanged_and_research_only(self):
        with TestClient(app) as client:
            response = client.get("/api/brokers/status")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["live_broker_data_available"])
        self.assertFalse(body["broker_execution"])
        self.assertFalse(body["real_money"])
        self.assertTrue(all(
            broker["connection"] == "not_connected"
            and broker["credential_storage"] == "none"
            and broker["backend_receives_credentials"] is False
            for broker in body["brokers"]
        ))

    def test_ready_succeeds_when_storage_ok(self):
        with patch(
            "app.operational_routes.market_store.database_readiness",
            return_value={"status": "ready"},
        ), patch(
            "app.operational_routes.market_store.storage_headroom",
            return_value={"status": "ok"},
        ):
            with TestClient(app) as client:
                response = client.get("/api/ready")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ready")
        self.assertEqual(
            set(body["execution"]),
            {"paper_trading", "broker_execution", "paper_trading_simulated", "real_money"},
        )


if __name__ == "__main__":
    unittest.main()
