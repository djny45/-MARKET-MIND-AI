"""Tests for Issue #142: 550-agent global coordinator & staged, rollback-capable update lifecycle."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.global_agent_coordinator import (
    EXPECTED_AGENT_COUNT,
    build_global_coordinator_overview,
    list_agent_updates,
    propose_agent_update,
    publish_agent_update,
    rollback_agent_update,
    validate_agent_update,
)
from app.main import app


class GlobalAgentCoordinatorTests(unittest.TestCase):
    def test_reconciles_all_550_stable_agents_honestly(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "coord.db"
            overview = build_global_coordinator_overview(db_path=db)
            self.assertEqual(overview["roster_count"], EXPECTED_AGENT_COUNT)
            self.assertTrue(overview["reconciled"])
            self.assertEqual(len({a["agent_id"] for a in overview["agents"]}), 550)
            self.assertEqual(overview["health"], "unavailable")
            self.assertTrue(overview["research_only"])
            self.assertFalse(overview["broker_execution"])

    def test_staged_update_lifecycle_validate_publish_rollback_and_forbids_self_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "updates.db"

            # Rejects forbidden privileged / trade capabilities
            with self.assertRaises(ValueError):
                propose_agent_update(
                    worker_id="worker_001",
                    title="Auto trade",
                    diff_summary="Call place_order automatically",
                    proposed_payload={},
                    db_path=db,
                )

            # v1: propose -> validate -> publish
            u1 = propose_agent_update(
                worker_id="worker_001",
                title="Tighten NSE freshness check",
                diff_summary="Require IST close timestamp in summary",
                proposed_payload={"rule": "cite_ist_close"},
                db_path=db,
            )
            self.assertEqual(u1["version"], 1)
            self.assertEqual(u1["status"], "proposed")

            # Cannot publish before validation
            with self.assertRaises(ValueError):
                publish_agent_update(u1["update_id"], approver="yogesh", db_path=db)

            v1 = validate_agent_update(u1["update_id"], sandbox_passed=True, tests_passed=True, test_summary="10/10 ok", db_path=db)
            self.assertEqual(v1["status"], "validated")

            # Cannot self-approve
            with self.assertRaises(ValueError):
                publish_agent_update(u1["update_id"], approver="worker_001", db_path=db)

            p1 = publish_agent_update(u1["update_id"], approver="yogesh", permission_checked=True, db_path=db)
            self.assertEqual(p1["status"], "published")
            self.assertIsNone(p1["previous_version"])

            # v2: propose -> validate -> publish -> rollback restores v1
            u2 = propose_agent_update(
                worker_id="worker_001",
                title="Add volatility caveat",
                diff_summary="Include realized vol disclaimer",
                proposed_payload={"rule": "vol_caveat"},
                db_path=db,
            )
            validate_agent_update(u2["update_id"], sandbox_passed=True, tests_passed=True, db_path=db)
            p2 = publish_agent_update(u2["update_id"], approver="yogesh", db_path=db)
            self.assertEqual(p2["previous_version"], 1)

            rb = rollback_agent_update(u2["update_id"], operator="yogesh", reason="Regression in audit latency", db_path=db)
            self.assertEqual(rb["status"], "rolled_back")
            self.assertEqual(rb["restored_version"], 1)

            hist = list_agent_updates("worker_001", db_path=db)
            self.assertEqual(hist["active_version"], 1)
            self.assertGreaterEqual(len(hist["audit_events"]), 6)

    def test_coordinator_overview_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "api.db"
            with patch.dict(os.environ, {"MARKET_MIND_DB": str(db)}):
                client = TestClient(app)
                r = client.get("/api/analytical-agents/coordinator/overview")
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()["roster_count"], 550)


if __name__ == "__main__":
    unittest.main()
