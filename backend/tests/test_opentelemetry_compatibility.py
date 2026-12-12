"""Regression gate for the FastAPI/OpenTelemetry telemetry compatibility fix.

FastAPI 0.165.x calls ``opentelemetry._logs.get_logger`` with three positional
arguments. OpenTelemetry API 1.46.0 made every argument after ``name``
keyword-only, which turned every ASGI request into a ``TypeError``. This module
fails on that signature and passes only with the constrained runtime.
"""

import inspect
import os
import tempfile
import unittest

from importlib.metadata import version

from opentelemetry import _logs

_TMP_DIR = tempfile.mkdtemp(prefix="mm-otel-compat-")
os.environ.setdefault("MARKET_MIND_DB", os.path.join(_TMP_DIR, "market_mind.sqlite"))


class OpenTelemetryCompatibilityTests(unittest.TestCase):
    def test_get_logger_accepts_fastapi_positional_call(self):
        parameters = inspect.signature(_logs.get_logger).parameters.values()
        positional = [
            parameter
            for parameter in parameters
            if parameter.kind
            in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        self.assertGreaterEqual(
            len(positional),
            3,
            "opentelemetry._logs.get_logger no longer accepts FastAPI's three "
            "positional arguments; the <1.46 constraint is required",
        )

    def test_get_logger_accepts_schema_url_keyword(self):
        parameters = inspect.signature(_logs.get_logger).parameters
        self.assertIn("schema_url", parameters)
        self.assertNotEqual(parameters["schema_url"].kind, inspect.Parameter.POSITIONAL_ONLY)

    def test_ready_endpoint_succeeds_with_telemetry_enabled(self):
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as client:
            response = client.get("/api/ready")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ready")

    def test_runtime_version_is_below_incompatible_release(self):
        raw = version("opentelemetry-api")
        parts = tuple(int(part) for part in raw.split(".")[:2])
        self.assertLess(parts, (1, 46), f"incompatible opentelemetry-api {raw}")


if __name__ == "__main__":
    unittest.main()
