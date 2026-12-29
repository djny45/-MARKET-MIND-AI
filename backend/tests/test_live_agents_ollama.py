"""Tests for explicit self-hosted Ollama agent support, telemetry hardening,
Docker Compose wiring, and read-only bearer bridge under user auth."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import yaml
from fastapi.testclient import TestClient

from app.analytical_agent_tasks import (
    enqueue_research_task,
    execute_queued_research_task,
)
from app.auth_crypto import hash_password
from app.intelligence_core import (
    IntelligenceCoreError,
    intelligence_core_status,
    synthesize_research,
)
from app.main import app
from app.operational_telemetry import reconcile_agent_telemetry
from app.user_auth import CSRF_HEADER

ROOT = Path(__file__).resolve().parents[2]


class OllamaExplicitProviderTests(unittest.TestCase):
    def test_no_silent_phi3_default_when_ollama_model_missing(self):
        env = {
            "INTELLIGENCE_CORE_ENABLED": "true",
            "INTELLIGENCE_CORE_PROVIDER": "ollama",
            "MARKET_MIND_MODEL_PROVIDER": "ollama",
            "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
        }
        opener = Mock()
        with patch.dict(os.environ, env, clear=True):
            status = intelligence_core_status()
            self.assertFalse(status["enabled"])
            self.assertIsNone(status["model"])
            self.assertEqual(status["status"], "provider_not_configured")

            direct = synthesize_research({"facts": ["x"]}, opener=opener)
            self.assertEqual(direct["status"], "provider_not_configured")
            self.assertIsNone(direct["summary"])

            agent_res = synthesize_research({"facts": ["x"]}, agent_id="worker_001", opener=opener)
            self.assertEqual(agent_res["status"], "provider_not_configured")
            self.assertIsNone(agent_res["summary"])
        opener.assert_not_called()

    def test_agent_task_routes_to_explicit_ollama_without_mercury_fallback(self):
        env = {
            "INTELLIGENCE_CORE_ENABLED": "true",
            "MARKET_MIND_MODEL_PROVIDER": "ollama",
            "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
            "OLLAMA_MODEL": "qwen2.5:1.5b",
            "INCEPTION_API_KEY": "should-never-be-used",
            "MARKET_MIND_PREMIUM_MODEL": "mercury-3",
        }
        response = Mock()
        response.read.return_value = json.dumps({
            "response": "## Findings\nObserved supplied data only."
        }).encode("utf-8")
        response.headers = {}
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        opener = Mock(return_value=response)

        with patch.dict(os.environ, env, clear=True):
            result = synthesize_research(
                {"facts": ["NIFTY 50 closed"]},
                agent_id="worker_001",
                opener=opener,
            )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["provider"], "ollama_local")
        self.assertEqual(result["model"], "qwen2.5:1.5b")
        self.assertIn("Findings", result["summary"])
        req = opener.call_args.args[0]
        self.assertEqual(req.full_url, "http://127.0.0.1:11434/api/generate")
        self.assertEqual(json.loads(req.data.decode("utf-8"))["model"], "qwen2.5:1.5b")

    def test_non_loopback_ollama_requires_explicit_opt_in_and_allowlist(self):
        base = {
            "INTELLIGENCE_CORE_ENABLED": "true",
            "INTELLIGENCE_CORE_PROVIDER": "ollama",
            "OLLAMA_BASE_URL": "http://ollama:11434",
            "OLLAMA_MODEL": "qwen2.5:1.5b",
        }
        # Default: rejected
        with patch.dict(os.environ, base, clear=True):
            with self.assertRaises(IntelligenceCoreError):
                intelligence_core_status()

        # Opt-in without allowlist: rejected
        with patch.dict(os.environ, {**base, "OLLAMA_ALLOW_NON_LOOPBACK": "true"}, clear=True):
            with self.assertRaisesRegex(IntelligenceCoreError, "OLLAMA_ALLOWED_HOSTS"):
                intelligence_core_status()

        # Opt-in with wrong host in allowlist: rejected
        with patch.dict(
            os.environ,
            {**base, "OLLAMA_ALLOW_NON_LOOPBACK": "true", "OLLAMA_ALLOWED_HOSTS": "other-host"},
            clear=True,
        ):
            with self.assertRaisesRegex(IntelligenceCoreError, "not in OLLAMA_ALLOWED_HOSTS"):
                intelligence_core_status()

        # Opt-in with matching host in allowlist: allowed
        with patch.dict(
            os.environ,
            {**base, "OLLAMA_ALLOW_NON_LOOPBACK": "true", "OLLAMA_ALLOWED_HOSTS": "ollama"},
            clear=True,
        ):
            status = intelligence_core_status()
            self.assertTrue(status["enabled"])
            self.assertEqual(status["provider"], "ollama_local")
            self.assertEqual(status["model"], "qwen2.5:1.5b")


class TelemetryStaleAndResultStatusTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = Path(self._tmp.name) / "telemetry_hardening.sqlite"
        self._env = patch.dict(os.environ, {"MARKET_MIND_DB": str(self.db_path)}, clear=False)
        self._env.start()
        self.addCleanup(self._env.stop)

    def _write_heartbeat(self, state: str, heartbeat_at: str, poll: float = 2.0):
        # Ensure schema exists via enqueue or direct creation
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS analytical_agent_supervisor_heartbeat (
                    singleton_id INTEGER PRIMARY KEY,
                    instance_id TEXT NOT NULL,
                    process_id INTEGER NOT NULL,
                    state TEXT NOT NULL,
                    heartbeat_at TEXT NOT NULL,
                    poll_interval_seconds REAL NOT NULL,
                    batch_size INTEGER NOT NULL,
                    max_concurrency INTEGER NOT NULL,
                    last_error_type TEXT
                )"""
            )
            conn.execute(
                """INSERT OR REPLACE INTO analytical_agent_supervisor_heartbeat
                   (singleton_id, instance_id, process_id, state, heartbeat_at,
                    poll_interval_seconds, batch_size, max_concurrency, last_error_type)
                   VALUES (1, 'pid-42', 42, ?, ?, ?, 50, 4, NULL)""",
                (state, heartbeat_at, poll),
            )
            conn.commit()
        finally:
            conn.close()

    def test_stale_supervisor_heartbeat_reports_stale_not_available(self):
        now = datetime(2026, 12, 29, 14, 0, 0, tzinfo=timezone.utc)
        old = (now - timedelta(seconds=120)).isoformat()
        self._write_heartbeat("running", old)
        payload = reconcile_agent_telemetry(db_path=self.db_path, now=now)
        self.assertEqual(payload["telemetry_status"], "STALE")
        self.assertEqual(payload["supervisor_status"], "stale")
        self.assertFalse(payload["supervisor_heartbeat"]["is_live"])

    def test_stopped_and_failed_supervisor_report_unavailable(self):
        now = datetime(2026, 12, 29, 14, 0, 0, tzinfo=timezone.utc)
        fresh = (now - timedelta(seconds=1)).isoformat()
        for state in ("stopped", "failed"):
            with self.subTest(state=state):
                self._write_heartbeat(state, fresh)
                payload = reconcile_agent_telemetry(db_path=self.db_path, now=now)
                self.assertEqual(payload["telemetry_status"], "UNAVAILABLE")
                self.assertEqual(payload["supervisor_status"], state)
                self.assertFalse(payload["supervisor_heartbeat"]["is_live"])

    def test_task_without_llm_result_does_not_show_as_llm_success(self):
        queued = enqueue_research_task("worker_003", "Check trend without LLM.", {"symbol": "NIFTY"})
        with patch.dict(
            os.environ,
            {
                "MARKET_MIND_DB": str(self.db_path),
                "INTELLIGENCE_CORE_ENABLED": "true",
                "MARKET_MIND_MODEL_PROVIDER": "ollama",
                "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
                "OLLAMA_MODEL": "",
            },
            clear=False,
        ):
            self.assertTrue(execute_queued_research_task(queued["task_id"]))

        payload = reconcile_agent_telemetry(worker_id="worker_003", db_path=self.db_path)
        tel = payload["agents"][0]["operational_telemetry"]
        self.assertEqual(tel["status"], "AVAILABLE")
        self.assertEqual(tel["latest_task_status"], "completed")
        self.assertEqual(tel["latest_result_status"], "provider_not_configured")
        self.assertFalse(tel["llm_result_available"])
        self.assertIsNone(tel["llm_provider"])
        self.assertIsNone(tel["latest_summary_excerpt"])

    def test_task_with_ollama_result_surfaces_llm_metadata(self):
        queued = enqueue_research_task("worker_004", "Summarize supplied candle facts.", {"close": 24000})
        fake_synthesis = {
            "status": "completed",
            "core_id": "shared_central_intelligence",
            "provider": "ollama_local",
            "agent_id": "worker_004",
            "model_tier": "premium",
            "model": "qwen2.5:1.5b",
            "summary": "## Findings\nSupplied close is 24000.",
        }
        with patch("app.analytical_agent_tasks.synthesize_research", return_value=fake_synthesis):
            self.assertTrue(execute_queued_research_task(queued["task_id"]))

        payload = reconcile_agent_telemetry(worker_id="worker_004", db_path=self.db_path)
        tel = payload["agents"][0]["operational_telemetry"]
        self.assertEqual(tel["latest_result_status"], "completed_with_llm")
        self.assertTrue(tel["llm_result_available"])
        self.assertEqual(tel["llm_provider"], "ollama_local")
        self.assertEqual(tel["llm_model"], "qwen2.5:1.5b")
        self.assertIn("24000", tel["latest_summary_excerpt"])


class ComposeOllamaWiringTests(unittest.TestCase):
    def test_compose_wires_ollama_and_supervisor_env(self):
        compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
        services = compose["services"]
        self.assertIn("ollama", services)
        self.assertIn("ollama_models", compose["volumes"])
        self.assertNotIn("ports", services["ollama"])
        self.assertEqual(services["ollama"]["security_opt"], ["no-new-privileges:true"])
        self.assertEqual(services["ollama"]["cap_drop"], ["ALL"])

        sup = services["agent-supervisor"]
        self.assertIn({"path": "./backend/.env", "required": False}, sup.get("env_file", []))
        sup_env = sup["environment"]
        for key in (
            "INTELLIGENCE_CORE_ENABLED",
            "MARKET_MIND_MODEL_PROVIDER",
            "OLLAMA_BASE_URL",
            "OLLAMA_ALLOW_NON_LOOPBACK",
            "OLLAMA_ALLOWED_HOSTS",
            "OLLAMA_MODEL",
            "MARKET_MIND_DAILY_CYCLE_ENABLED",
        ):
            self.assertIn(key, sup_env, key)
        self.assertIn("false", str(sup_env["MARKET_MIND_DAILY_CYCLE_ENABLED"]))


class BearerReadOnlyUnderUserAuthTests(unittest.TestCase):
    def test_bearer_reads_telemetry_while_writes_require_session(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        bearer = "b" * 40
        users = json.dumps([
            {"username": "analyst1", "password_hash": hash_password("analyst-long-password"), "role": "analyst"},
        ])
        env = {
            "MARKET_MIND_DB": tmp.name + "/auth.db",
            "MARKET_MIND_USER_AUTH": "true",
            "MARKET_MIND_USERS": users,
            "API_AUTH_REQUIRED": "true",
            "API_AUTH_TOKEN": bearer,
            "MARKET_MIND_REQUIRE_ORIGIN": "false",
            "MARKET_MIND_SECURE_COOKIES": "false",
        }
        with patch.dict(os.environ, env, clear=False):
            client = TestClient(app)
            # Unauthenticated GET denied
            self.assertEqual(client.get("/api/workers/telemetry?limit=1").status_code, 401)
            # Valid bearer GET succeeds (read-only viewer)
            ok = client.get("/api/workers/telemetry?limit=1", headers={"Authorization": f"Bearer {bearer}"})
            self.assertEqual(ok.status_code, 200)
            # Bearer cannot mutate (enqueue task)
            denied_write = client.post(
                "/api/analytical-agents/worker_001/tasks/queue",
                json={"brief": "test"},
                headers={"Authorization": f"Bearer {bearer}"},
            )
            self.assertEqual(denied_write.status_code, 401)
            # Logged-in analyst session + CSRF can enqueue task
            login = client.post("/api/auth/login", json={"username": "analyst1", "password": "analyst-long-password"})
            self.assertEqual(login.status_code, 200)
            csrf = login.json()["csrf_token"]
            queued = client.post(
                "/api/analytical-agents/worker_001/tasks/queue",
                json={"brief": "Research brief via session"},
                headers={CSRF_HEADER: csrf},
            )
            self.assertEqual(queued.status_code, 202)


if __name__ == "__main__":
    unittest.main()
