"""Route-registration regression tests for the registry_routes extraction.

/api/worker-registry, /api/intelligence-core (+health/synthesize),
/api/worker-runtime and /api/workers moved from main.py into
registry_routes.py without changing paths, request/response shapes,
status codes, operation IDs, or error mapping.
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
    ("/api/worker-registry", "GET"): "worker_registry_api_worker_registry_get",
    ("/api/intelligence-core", "GET"): "intelligence_core_api_intelligence_core_get",
    ("/api/intelligence-core/health", "GET"): "intelligence_core_health_api_intelligence_core_health_get",
    ("/api/intelligence-core/synthesize", "POST"): "intelligence_core_synthesis_api_intelligence_core_synthesize_post",
    ("/api/worker-runtime", "GET"): "worker_runtime_api_worker_runtime_get",
    ("/api/workers", "GET"): "workers_api_workers_get",
}


class RegistryRoutesRegistrationTests(unittest.TestCase):
    def test_routes_registered_exactly_once_with_preserved_operation_ids(self):
        openapi_paths = app.openapi()["paths"]
        for (path, method), operation_id in EXPECTED.items():
            matches = _routes_for(path, method)
            self.assertEqual(len(matches), 1, f"{method} {path} registered {len(matches)} times")
            self.assertEqual(openapi_paths[path][method.lower()]["operationId"], operation_id)

    def test_worker_registry_and_runtime_via_http(self):
        with TestClient(app, raise_server_exceptions=False) as client:
            registry = client.get("/api/worker-registry")
            runtime = client.get("/api/worker-runtime")
            workers = client.get("/api/workers?limit=3")
        self.assertEqual(registry.status_code, 200)
        self.assertIn("manifest", registry.json())
        self.assertEqual(runtime.status_code, 200)
        self.assertEqual(workers.status_code, 200)
        self.assertEqual(workers.json()["count"], 3)


if __name__ == "__main__":
    unittest.main()
