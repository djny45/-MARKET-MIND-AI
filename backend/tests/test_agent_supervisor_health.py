"""Operational health check and safe structured logging for agent-supervisor."""
import json
import logging
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.agent_supervisor_health import supervisor_health_check
from app.analytical_agent_tasks import _SafeJsonLogFormatter, _write_supervisor_heartbeat, agent_supervisor_status


class SupervisorHealthTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(self._tmp.name, "supervisor.db")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self._tmp.cleanup()

    def test_unhealthy_without_heartbeat(self):
        result = supervisor_health_check()
        self.assertEqual(result["status"], "unhealthy")
        self.assertEqual(result["supervisor_health"], "not_started")
        self.assertEqual(result["sqlite_quick_check"], "ok")

    def test_healthy_with_fresh_heartbeat(self):
        token = "supervisor-test-token"
        self.assertTrue(_write_supervisor_heartbeat(
            "running", 2.0, 50, 4, None, lease_token=token,
            expires_at=(datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
        ))
        result = supervisor_health_check()
        self.assertEqual(result["status"], "healthy")
        self.assertEqual(result["supervisor_health"], "healthy")
        self.assertTrue(result["process_alive"])
        self.assertNotIn(token, json.dumps(result))

    def test_stale_heartbeat_is_unhealthy(self):
        from app.analytical_agent_tasks import _connect

        with _connect() as db:
            db.execute(
                """INSERT INTO analytical_agent_supervisor_heartbeat
                   (singleton_id,instance_id,process_id,state,heartbeat_at,poll_interval_seconds,batch_size,max_concurrency,last_error_type)
                   VALUES (1,'pid-old',999999,'running',?,2.0,50,4,NULL)""",
                ((datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(),),
            )
        self.assertEqual(supervisor_health_check()["status"], "unhealthy")
        self.assertEqual(agent_supervisor_status()["supervisor_health"], "stale")

    def test_slow_daily_cycle_does_not_stall_supervisor_heartbeat(self):
        import threading
        import time
        from app.analytical_agent_tasks import run_supervisor

        def slow_cycle(**_kw):
            time.sleep(3)
            return {"status": "skipped"}

        started = time.monotonic()
        with patch.dict(os.environ, {"MARKET_MIND_DAILY_CYCLE_ENABLED": "true"}), \
             patch("app.daily_intelligence.due_cycle", side_effect=slow_cycle):
            result = run_supervisor(threading.Event(), poll_interval_seconds=0.2,
                                    batch_size=5, max_concurrency=2, max_cycles=2)
        elapsed = time.monotonic() - started
        self.assertEqual(result["status"], "cycle_limit_reached")
        self.assertLess(elapsed, 2.5)
        status = supervisor_health_check()
        self.assertLess(status["heartbeat_age_seconds"], 5)
        self.assertEqual(status["supervisor_health"], "stopped")

    def test_safe_json_log_formatter_redacts_secrets(self):
        formatter = _SafeJsonLogFormatter()
        record = logging.LogRecord("agent", logging.INFO, __file__, 1,
                                   "Using api_key=SUPERSECRET Bearer token=ABC", (), None)
        line = formatter.format(record)
        parsed = json.loads(line)
        self.assertEqual(parsed["service"], "agent-supervisor")
        self.assertIn("[redacted log message]", parsed["event"])
        self.assertNotIn("SUPERSECRET", line)
        self.assertNotIn("ABC", line)
        safe = formatter.format(logging.LogRecord("agent", logging.INFO, __file__, 1,
                                                  "Supervisor stopped after 3 polling cycles", (), None))
        self.assertEqual(json.loads(safe)["event"], "Supervisor stopped after 3 polling cycles")


if __name__ == "__main__":
    unittest.main()
