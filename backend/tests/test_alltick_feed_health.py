"""Tests for Issue #149: inactive n8n AllTick feed-health & provenance workflow."""
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.alltick_feed_health import (
    get_feed_health_event,
    record_feed_health_event,
    validate_feed_health_event,
)
from app.main import app

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = REPO_ROOT / "docs" / "n8n" / "alltick-feed-health-workflow.json"
FIXTURES_DIR = REPO_ROOT / "docs" / "n8n" / "fixtures" / "alltick"
CHECKER_PATH = REPO_ROOT / ".agents" / "skills" / "n8n-workflow-check" / "scripts" / "check_workflow.py"


class AllTickFeedHealthWorkflowTests(unittest.TestCase):
    def test_workflow_passes_structural_checker_and_is_inactive_without_secrets(self):
        spec = importlib.util.spec_from_file_location("check_workflow", CHECKER_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        wf = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
        self.assertIs(wf["active"], False)
        errors = mod.check(wf)
        self.assertEqual(errors, [], f"Structural check errors: {errors}")

        raw = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertNotIn("place_order", raw.lower())
        self.assertNotIn("subscribe_symbol", raw.lower())

    def test_fixtures_healthy_missing_timestamp_duplicate_and_disconnected(self):
        healthy = json.loads((FIXTURES_DIR / "healthy.json").read_text(encoding="utf-8"))
        missing_ts = json.loads((FIXTURES_DIR / "missing_timestamp.json").read_text(encoding="utf-8"))
        dup = json.loads((FIXTURES_DIR / "duplicate.json").read_text(encoding="utf-8"))
        disconnected = json.loads((FIXTURES_DIR / "disconnected.json").read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "alltick_fh.db"

            # 1. Healthy fixture records cleanly with zero alerts
            r1 = record_feed_health_event(healthy, db_path=db)
            self.assertTrue(r1["recorded"])
            self.assertFalse(r1["duplicate"])
            self.assertEqual(r1["alerts"], [])

            # 2. Missing timestamp is rejected
            with self.assertRaises(ValueError):
                record_feed_health_event(missing_ts, db_path=db)

            # 3. Cross-run duplicate is deduplicated idempotently
            r_dup = record_feed_health_event(dup, db_path=db)
            self.assertFalse(r_dup["recorded"])
            self.assertTrue(r_dup["duplicate"])
            self.assertEqual(r_dup["event_id"], r1["event_id"])

            # 4. Disconnected fixture raises all expected operational alerts
            r_disc = record_feed_health_event(disconnected, db_path=db)
            self.assertTrue(r_disc["recorded"])
            for expected in (
                "disconnected_stream",
                "repeated_heartbeat_timeout",
                "sequence_gap",
                "unknown_symbol",
                "product_cap_reached",
                "rate_limit_605_606",
                "stale_last_tick",
            ):
                self.assertIn(expected, r_disc["alerts"])

            # 5. Timeout-as-uncertain lookup finds persisted event
            inspected = get_feed_health_event(r1["event_id"], db_path=db)
            self.assertIsNotNone(inspected)
            self.assertEqual(inspected["status"], "healthy")

    def test_rejects_negative_counts_bad_provider_and_leaked_tokens(self):
        base = json.loads((FIXTURES_DIR / "healthy.json").read_text(encoding="utf-8"))

        bad_count = {**base, "sequence_gap_count": -1}
        with self.assertRaises(ValueError):
            validate_feed_health_event(bad_count)

        bad_provider = {**base, "provider": "unknown_feed"}
        with self.assertRaises(ValueError):
            validate_feed_health_event(bad_provider)

        leaked_token = {**base, "reason": "ALLTICK_API_TOKEN=secret_value_here"}
        with self.assertRaises(ValueError):
            validate_feed_health_event(leaked_token)

        auth_401 = {**base, "status": "auth_error", "http_status_code": 401, "reason": "HTTP 401 unauthorized"}
        norm = validate_feed_health_event(auth_401)
        self.assertIn("auth_error_401", norm["alerts"])

    def test_api_endpoints_record_deduplicate_and_inspect(self):
        healthy = json.loads((FIXTURES_DIR / "healthy.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "api.db"
            with patch.dict(os.environ, {"MARKET_MIND_DB": str(db)}):
                client = TestClient(app)
                r1 = client.post("/api/alltick/feed-health/events", json=healthy)
                self.assertEqual(r1.status_code, 200)
                self.assertTrue(r1.json()["recorded"])

                r2 = client.post("/api/alltick/feed-health/events", json=healthy)
                self.assertEqual(r2.status_code, 200)
                self.assertTrue(r2.json()["duplicate"])

                r3 = client.get(f"/api/alltick/feed-health/events/{healthy['event_id']}")
                self.assertEqual(r3.status_code, 200)
                self.assertEqual(r3.json()["provider"], "alltick")


if __name__ == "__main__":
    unittest.main()
