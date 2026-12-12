"""Tests for versioned per-worker configuration records (agent_config).

Covers: monotonic versioning with preserved history, per-worker isolation
and cross-agent non-visibility, persistence recovery from the SQLite file,
input validation, and concurrent-writer version uniqueness.
"""
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from app.agent_config import (
    current_config,
    get_config_version,
    list_config_versions,
    record_config_version,
)
from app.workers import list_workers

WORKER_A = list_workers()[0]["id"]
WORKER_B = list_workers()[1]["id"]


class AgentConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(self.temp.name, "cfg.db")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def _record(self, worker=WORKER_A, config=None, **overrides):
        kwargs = {
            "source_kind": "improvement_proposal",
            "source_ref": "proposal-123",
            "actor": "operator-1",
            "rationale": "approved after staging",
        }
        kwargs.update(overrides)
        return record_config_version(worker, config or {"prompt_ref": "v-test"}, **kwargs)

    def test_versions_are_monotonic_and_history_is_preserved(self):
        first = self._record(config={"prompt_ref": "p1"})
        second = self._record(config={"prompt_ref": "p2", "skills": ["s1"]})
        self.assertEqual((first["version"], second["version"]), (1, 2))
        listing = list_config_versions(WORKER_A)
        self.assertEqual(listing["total_versions"], 2)
        self.assertEqual([v["version"] for v in listing["versions"]], [2, 1])
        historical = get_config_version(WORKER_A, 1)
        self.assertEqual(historical["config"], {"prompt_ref": "p1"})
        self.assertEqual(current_config(WORKER_A)["version"], 2)

    def test_isolation_between_workers(self):
        self._record(WORKER_A, {"prompt_ref": "a"})
        self.assertEqual(list_config_versions(WORKER_B)["total_versions"], 0)
        self.assertIsNone(current_config(WORKER_B))
        self._record(WORKER_B, {"prompt_ref": "b"})
        self.assertEqual(get_config_version(WORKER_A, 1)["config"], {"prompt_ref": "a"})
        self.assertEqual(get_config_version(WORKER_B, 1)["config"], {"prompt_ref": "b"})

    def test_persistence_recovers_after_reconnect(self):
        self._record(config={"strategy_ref": "persist-me"})
        # A fresh read goes through a new connection to the same file,
        # which is the recovery path after a process restart.
        recovered = get_config_version(WORKER_A, 1)
        self.assertEqual(recovered["config"], {"strategy_ref": "persist-me"})
        self.assertTrue(Path(self.temp.name, "cfg.db").is_file())

    def test_unknown_worker_rejected_everywhere(self):
        with self.assertRaises(ValueError):
            self._record("not-a-worker")
        with self.assertRaises(ValueError):
            list_config_versions("not-a-worker")
        with self.assertRaises(ValueError):
            get_config_version("not-a-worker", 1)
        with self.assertRaises(ValueError):
            current_config("not-a-worker")

    def test_invalid_inputs_rejected(self):
        with self.assertRaises(ValueError):
            self._record(config=["not", "a", "dict"])
        with self.assertRaises(ValueError):
            self._record(config={"x": float("nan")})
        with self.assertRaises(ValueError):
            self._record(config={"x": "y" * 13000})
        with self.assertRaises(ValueError):
            self._record(source_kind="auto_deploy")
        with self.assertRaises(ValueError):
            self._record(source_ref="  ")
        with self.assertRaises(ValueError):
            self._record(actor="")
        with self.assertRaises(ValueError):
            get_config_version(WORKER_A, 0)
        with self.assertRaises(ValueError):
            list_config_versions(WORKER_A, limit=0)

    def test_missing_version_returns_none(self):
        self.assertIsNone(get_config_version(WORKER_A, 99))

    def test_concurrent_writers_get_unique_monotonic_versions(self):
        def write(index):
            return record_config_version(
                WORKER_A, {"writer": index},
                source_kind="manual_review", source_ref=f"review-{index}", actor="operator-1",
            )["version"]

        with ThreadPoolExecutor(max_workers=8) as pool:
            versions = list(pool.map(write, range(16)))
        self.assertEqual(sorted(versions), list(range(1, 17)))
        self.assertEqual(list_config_versions(WORKER_A, limit=50)["total_versions"], 16)


if __name__ == "__main__":
    unittest.main()
