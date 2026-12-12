import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.market_store import database_readiness
from app.provider_lifecycle_store import (
    get_provider_lifecycle_summary,
    record_provider_lifecycle_event,
)


class ProviderLifecycleStoreTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = os.path.join(self.tempdir.name, "lifecycle.sqlite")
        self.env = patch.dict(os.environ, {"MARKET_MIND_DB": self.database})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tempdir.cleanup()

    def test_empty_database_migrates_to_schema_v2(self):
        readiness = database_readiness()
        # Chain after #122 renumbering: v1 baseline, v2 lifecycle,
        # v3 provider_symbol, v4 observation-identity rebuild.
        self.assertEqual(readiness["schema_version"], 4)
        with sqlite3.connect(self.database) as connection:
            columns = {
                row[1] for row in connection.execute(
                    "PRAGMA table_info(provider_lifecycle_events)"
                )
            }
        self.assertTrue({"provider", "event_id", "event_type", "event_at", "received_at"}.issubset(columns))

    def test_event_is_durable_and_duplicate_delivery_is_idempotent(self):
        event_at = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
        received_at = datetime(2026, 12, 2, 10, 0, 2, tzinfo=timezone.utc)
        first = record_provider_lifecycle_event(
            "public-feed", "disconnect-001", "disconnected",
            event_at=event_at, received_at=received_at,
        )
        second = record_provider_lifecycle_event(
            "public-feed", "disconnect-001", "disconnected",
            event_at=event_at, received_at=received_at,
        )
        self.assertTrue(first["inserted"])
        self.assertFalse(second["inserted"])
        summary = get_provider_lifecycle_summary("public-feed")
        self.assertEqual(summary["event_count"], 1)
        self.assertEqual(summary["latest"]["event_at"], event_at.isoformat())
        self.assertEqual(summary["latest"]["received_at"], received_at.isoformat())

    def test_out_of_order_event_is_retained_without_replacing_latest_state(self):
        latest = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
        older = latest - timedelta(minutes=5)
        record_provider_lifecycle_event("public-feed", "event-new", "disconnected", event_at=latest)
        record_provider_lifecycle_event("public-feed", "event-old", "connected", event_at=older)
        summary = get_provider_lifecycle_summary("public-feed")
        self.assertEqual(summary["event_count"], 2)
        self.assertEqual(summary["latest"]["event_id"], "event-new")
        self.assertEqual(summary["latest"]["event_type"], "disconnected")

    def test_event_validation_rejects_unknown_types_empty_ids_and_naive_times(self):
        now = datetime.now(timezone.utc)
        with self.assertRaises(ValueError):
            record_provider_lifecycle_event("public-feed", "x", "unknown", event_at=now)
        with self.assertRaises(ValueError):
            record_provider_lifecycle_event("public-feed", " ", "heartbeat", event_at=now)
        with self.assertRaises(ValueError):
            record_provider_lifecycle_event(
                "public-feed", "naive", "heartbeat", event_at=datetime(2026, 12, 2),
            )

    def test_summary_is_bounded_and_sorted_newest_first(self):
        base = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
        for index in range(5):
            record_provider_lifecycle_event(
                "public-feed", f"event-{index}", "heartbeat",
                event_at=base + timedelta(seconds=index),
            )
        summary = get_provider_lifecycle_summary("public-feed", limit=2)
        self.assertEqual(summary["event_count"], 5)
        self.assertEqual(len(summary["events"]), 2)
        self.assertEqual([item["event_id"] for item in summary["events"]], ["event-4", "event-3"])


if __name__ == "__main__":
    unittest.main()
