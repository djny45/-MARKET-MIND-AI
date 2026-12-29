"""Regression tests for Issue #150: no simulated operational telemetry.

Verifies:
- Roster identity is strictly separated from operational runtime telemetry.
- Missing persisted runtime state fails closed as UNAVAILABLE (never fabricated).
- Operational mode is deterministic with zero random mutation across calls.
- Demo simulation is strictly opt-in (default OFF) and fails closed (403) unless
  MARKET_MIND_ALLOW_DEMO_SIMULATION=1 is explicitly set.
- Duplicate or non-contiguous agent IDs are rejected.
- All 550 stable IDs reconcile cleanly with persisted SQLite task/heartbeat state.
"""
from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app.analytical_agent_tasks import enqueue_research_task
from app.main import app
from app.operational_telemetry import (
    DEMO_SIMULATION_ENV_VAR,
    EXPECTED_ROSTER_COUNT,
    is_demo_simulation_enabled,
    reconcile_agent_telemetry,
    validate_roster_identities,
)
from app.workers import list_workers


class OperationalTelemetry150Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = Path(self._tmp.name) / "telemetry_150.sqlite"
        self._env_patch = mock.patch.dict(
            os.environ,
            {"MARKET_MIND_DB": str(self.db_path)},
            clear=False,
        )
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        os.environ.pop(DEMO_SIMULATION_ENV_VAR, None)

    def test_operational_mode_fails_closed_unavailable_without_persisted_records(self):
        payload = reconcile_agent_telemetry(db_path=self.db_path)
        self.assertEqual(payload["telemetry_status"], "UNAVAILABLE")
        self.assertEqual(payload["data_origin"], "unavailable")
        self.assertTrue(payload["operational"])
        self.assertFalse(payload["demo_mode"])
        self.assertTrue(payload["research_only"])
        self.assertFalse(payload["broker_execution"])
        self.assertFalse(payload["randomized_mutation"])
        self.assertEqual(payload["count"], EXPECTED_ROSTER_COUNT)
        self.assertIsNone(payload["supervisor_heartbeat"])
        self.assertEqual(payload["provenance"]["freshness"], "unavailable")
        self.assertIsNone(payload["provenance"]["latest_event_at"])
        self.assertTrue(payload["reconciliation"]["reconciled"])
        self.assertEqual(payload["reconciliation"]["persisted_task_agents"], 0)

        for entry in payload["agents"]:
            self.assertEqual(entry["roster_identity"]["roster_kind"], "template_identity_only")
            self.assertEqual(entry["operational_telemetry"]["status"], "UNAVAILABLE")
            self.assertEqual(entry["operational_telemetry"]["task_count"], 0)
            self.assertIsNone(entry["operational_telemetry"]["latest_task_id"])
            self.assertNotIn("pnl", entry["operational_telemetry"])
            self.assertNotIn("accuracy", entry["operational_telemetry"])
            self.assertNotIn("latency_ms", entry["operational_telemetry"])

    def test_operational_mode_is_deterministic_no_random_mutation(self):
        first = reconcile_agent_telemetry(db_path=self.db_path)
        second = reconcile_agent_telemetry(db_path=self.db_path)
        strip = lambda items: [
            (
                item["roster_identity"],
                {k: v for k, v in item["operational_telemetry"].items() if k != "retrieved_at"},
            )
            for item in items
        ]
        self.assertEqual(strip(first["agents"]), strip(second["agents"]))

    def test_demo_simulation_defaults_off_and_requires_explicit_opt_in(self):
        self.assertFalse(is_demo_simulation_enabled({}))
        self.assertFalse(is_demo_simulation_enabled({DEMO_SIMULATION_ENV_VAR: "0"}))
        self.assertFalse(is_demo_simulation_enabled({DEMO_SIMULATION_ENV_VAR: "false"}))
        self.assertTrue(is_demo_simulation_enabled({DEMO_SIMULATION_ENV_VAR: "1"}))

        with self.assertRaises(PermissionError):
            reconcile_agent_telemetry(include_demo=True, db_path=self.db_path, env={})

        demo = reconcile_agent_telemetry(
            include_demo=True,
            limit=5,
            db_path=self.db_path,
            env={DEMO_SIMULATION_ENV_VAR: "1"},
        )
        self.assertTrue(demo["demo_mode"])
        self.assertFalse(demo["operational"])
        self.assertEqual(demo["telemetry_status"], "DEMO_SIMULATED")
        self.assertEqual(demo["data_origin"], "demo_simulation_opt_in")
        self.assertIn("DEMO SIMULATION", demo["disclosure"])
        self.assertEqual(demo["count"], 5)

    def test_duplicate_and_missing_roster_ids_are_rejected(self):
        workers = list_workers()
        self.assertEqual(len(validate_roster_identities(workers)), 550)

        dup = list(workers)
        dup[549] = dict(dup[0])
        with self.assertRaisesRegex(ValueError, "duplicate_agent_ids"):
            validate_roster_identities(dup)

        with self.assertRaisesRegex(ValueError, "agent_count_mismatch"):
            validate_roster_identities(workers[:10])

    def test_550_stable_ids_reconcile_with_persisted_sqlite_state(self):
        task = enqueue_research_task("worker_007", "Analyze NIFTY volatility regime.", {"symbol": "NIFTY"})
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                """INSERT OR REPLACE INTO analytical_agent_supervisor_heartbeat
                   (singleton_id, instance_id, process_id, state, heartbeat_at,
                    poll_interval_seconds, batch_size, max_concurrency, last_error_type)
                   VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)""",
                ("sup-test-1", 12345, "idle", datetime.now(timezone.utc).isoformat(), 5.0, 4, 2, None),
            )
            conn.commit()
        finally:
            conn.close()

        payload = reconcile_agent_telemetry(db_path=self.db_path)
        self.assertEqual(payload["telemetry_status"], "AVAILABLE")
        self.assertEqual(payload["data_origin"], "persisted_sqlite_runtime")
        self.assertEqual(payload["reconciliation"]["roster_count"], 550)
        self.assertEqual(payload["reconciliation"]["unique_roster_ids"], 550)
        self.assertEqual(payload["reconciliation"]["persisted_task_agents"], 1)
        self.assertEqual(payload["reconciliation"]["unmatched_db_agent_ids"], [])
        self.assertTrue(payload["reconciliation"]["reconciled"])
        self.assertIsNotNone(payload["supervisor_heartbeat"])
        self.assertEqual(payload["supervisor_heartbeat"]["instance_id"], "sup-test-1")

        by_id = {entry["roster_identity"]["id"]: entry for entry in payload["agents"]}
        w7 = by_id["worker_007"]["operational_telemetry"]
        self.assertEqual(w7["status"], "AVAILABLE")
        self.assertEqual(w7["latest_task_id"], task["task_id"])
        self.assertEqual(w7["task_count"], 1)
        self.assertIsNotNone(w7["latest_event_at"])

        w1 = by_id["worker_001"]["operational_telemetry"]
        self.assertEqual(w1["status"], "UNAVAILABLE")
        self.assertEqual(w1["task_count"], 0)

    def test_http_routes_expose_telemetry_and_enforce_demo_opt_in(self):
        client = TestClient(app)
        resp = client.get("/api/workers/telemetry?limit=10")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["telemetry_status"], "UNAVAILABLE")
        self.assertEqual(body["count"], 10)
        self.assertFalse(body["demo_mode"])

        blocked_demo = client.get("/api/workers/telemetry?demo=true")
        self.assertEqual(blocked_demo.status_code, 403)

        single = client.get("/api/workers/worker_042/telemetry")
        self.assertEqual(single.status_code, 200)
        s_body = single.json()
        self.assertEqual(s_body["roster_identity"]["id"], "worker_042")
        self.assertEqual(s_body["operational_telemetry"]["status"], "UNAVAILABLE")

        missing = client.get("/api/workers/worker_999/telemetry")
        self.assertEqual(missing.status_code, 404)


if __name__ == "__main__":
    unittest.main()
