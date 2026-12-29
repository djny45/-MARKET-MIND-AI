"""Activation tests for the existing 550 registered research-agent templates.

Proves real task execution through the existing SQLite supervisor queue,
actual skill executions, independent agent state, heartbeats, duplicate-task
protection, unauthorized tool rejection, explicit provider failures,
provenance preservation, delegation and auth.
"""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import agent_live_runtime as live
from app.analytical_agent_tasks import execute_queued_research_task, get_research_task
from app.main import app
from app.quant_research import data as quant_data


def _returns(n=90, seed=7):
    import numpy as np
    return (0.0003 + 0.012 * np.random.default_rng(seed).normal(size=n)).tolist()


class AgentLiveRuntimeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(self._tmp.name, "agent_live.db")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self._tmp.cleanup()

    def test_registered_profiles_and_health_check_activates_ready_agent(self):
        telemetry = live.agent_runtime_telemetry()
        self.assertEqual(telemetry["registered_agent_profiles"], 550)
        self.assertEqual(telemetry["status_counts"]["REGISTERED"], 550)
        with patch.object(quant_data, "get_bars", return_value={
            "symbol": "AAPL", "interval": "1d", "count": 60,
            "bars": [],
        }) if False else patch("app.quant_research.data.load_verified_history") as mock_hist:
            from tests.test_capacity_calibration import _dataset
            mock_hist.return_value = _dataset(n=60)
            health = live.health_check_agent("worker_001", execute_probe=True, seed=42)
        self.assertEqual(health["status"], "READY")
        self.assertIsNotNone(health["last_task_id"])
        self.assertEqual(health["checks"]["brain"]["status"], "ok")
        self.assertEqual(health["checks"]["research_probe"]["status"], "completed")
        self.assertEqual(health["checks"]["research_probe"]["source_classification"], "OBSERVED")
        self.assertGreaterEqual(len(health["checks"]["research_probe"]["skills_executed"]), 1)
        task = get_research_task(health["last_task_id"])
        self.assertEqual(task["status"], "completed")
        body = task["result"]
        self.assertEqual(body["agent_id"], "worker_001")
        self.assertEqual(body["status"], "completed")
        self.assertTrue(body["skills_executed"])
        self.assertGreaterEqual(len(body["citations"]), 1)
        telemetry = live.agent_runtime_telemetry("worker_001")
        self.assertEqual(telemetry["agents"][0]["status"], "READY")
        self.assertGreaterEqual(telemetry["executed_count"] if "executed_count" in telemetry else len(telemetry["skill_executions"]), 1)

    def test_real_task_execution_persists_result_and_independent_agent_state(self):
        data = {"returns": _returns(80, seed=3)}
        first = live.enqueue_live_research_task(
            "worker_001", "volatility research on supplied series", data=data,
            tools=["statistical_validation", "volatility"], skills=["trader-scanner"],
        )
        second = live.enqueue_live_research_task(
            "worker_021", "volatility research on supplied series", data={"returns": _returns(80, seed=9)},
            tools=["statistical_validation", "volatility"], skills=["trader-scanner"],
        )
        self.assertEqual(first["status"], "queued")
        self.assertTrue(execute_queued_research_task(first["task_id"]))
        self.assertTrue(execute_queued_research_task(second["task_id"]))
        t1 = get_research_task(first["task_id"])
        t2 = get_research_task(second["task_id"])
        self.assertEqual(t1["status"], "completed")
        self.assertEqual(t2["status"], "completed")
        r1 = t1["result"]
        r2 = t2["result"]
        self.assertEqual(r1["agent_id"], "worker_001")
        self.assertEqual(r2["agent_id"], "worker_021")
        self.assertNotEqual(r1["diagnostics"]["daily_volatility"], r2["diagnostics"]["daily_volatility"])
        self.assertEqual(r1["evidence_classifications"]["source_series"], "OBSERVED_CALLER_SUPPLIED")
        self.assertIn("volatility_bootstrap_ci_95", r1["diagnostics"])
        self.assertIn("method", r1["diagnostics"]["volatility_bootstrap_ci_95"])
        self.assertEqual(r1["skills_executed"][0]["status"], "EXECUTED")
        self.assertGreater(r1["skills_executed"][0]["duration_ms"], 0)
        telemetry = live.agent_runtime_telemetry()
        skills = [s for s in telemetry["skill_executions"] if s["status"] == "EXECUTED"]
        self.assertGreaterEqual(len(skills), 2)

    def test_duplicate_task_protection(self):
        data = {"returns": _returns(60)}
        first = live.enqueue_live_research_task("worker_001", "duplicate test", data=data)
        second = live.enqueue_live_research_task("worker_001", "duplicate test", data=data)
        self.assertEqual(first["task_id"], second["task_id"])
        self.assertTrue(second["duplicate_suppressed"])
        self.assertTrue(execute_queued_research_task(first["task_id"]))
        self.assertFalse(execute_queued_research_task(second["task_id"]))

    def test_unauthorized_tools_and_skills_rejected(self):
        with self.assertRaisesRegex(live.AgentLiveError, "not permitted"):
            live.enqueue_live_research_task("worker_001", "bad tool", tools=["scenario_simulation"])
        with self.assertRaisesRegex(live.AgentLiveError, "unauthorized tool"):
            live.validate_tool_permissions("worker_001", ["shell_execution"])
        with self.assertRaisesRegex(live.AgentLiveError, "not assigned"):
            live.enqueue_live_research_task("worker_001", "bad skill", skills=["trader-news"])

    def test_us_equity_scope_for_technical_analysis(self):
        from tests.test_capacity_calibration import _dataset
        with patch("app.quant_research.data.load_verified_history", return_value=_dataset(n=50)) as mock_hist:
            task = live.enqueue_live_research_task(
                "worker_001", "US equity volatility research",
                data={"symbol": "AAPL", "market_group": "us", "limit": 40},
                tools=["verified_history", "statistical_validation"],
            )
            self.assertTrue(execute_queued_research_task(task["task_id"]))
        self.assertEqual(mock_hist.call_args.kwargs["market_group"], "us")
        result = get_research_task(task["task_id"])["result"]
        self.assertEqual(result["evidence_classifications"]["source_series"], "OBSERVED")
        self.assertEqual(result["provenance"]["provider"], "yahoo-us-equities")

    def test_provider_failure_is_explicit_and_not_fabricated(self):
        with patch("app.quant_research.data.load_verified_history", side_effect=RuntimeError("upstream down")):
            task = live.enqueue_live_research_task("worker_012", "provider outage probe")
            self.assertTrue(execute_queued_research_task(task["task_id"]))
        result = get_research_task(task["task_id"])["result"]
        self.assertEqual(result["evidence_classifications"]["source_series"], "UNAVAILABLE")
        self.assertIn("upstream down", result["diagnostics"]["unavailable_reason"])
        self.assertIsNone(result["provenance"]["provider"])

    def test_heartbeat_stale_detection_and_deadletter(self):
        alive = live.record_heartbeat("worker_001", process_id=os.getpid(), state="running")
        self.assertEqual(alive["state"], "running")
        telemetry = live.agent_runtime_telemetry("worker_001")
        self.assertTrue(telemetry["agents"][0]["heartbeat"]["online"])
        self.assertEqual(telemetry["workers_with_heartbeat"], 1)
        with live._connect() as db:
            stale = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
            db.execute("UPDATE agent_live_heartbeats SET heartbeat_at=? WHERE worker_id='worker_001'", (stale,))
        self.assertFalse(live.agent_runtime_telemetry("worker_001")["agents"][0]["heartbeat"]["online"])
        # Force two failed executions to verify dead-letter handling.
        with patch("app.quant_research.data.load_verified_history", side_effect=RuntimeError("down")):
            task = live.enqueue_live_research_task("worker_001", "deadletter probe", max_attempts=2)
        with patch.object(live, "run_research_pipeline", side_effect=RuntimeError("boom")):
            execute_queued_research_task(task["task_id"])
        with live._connect() as db:
            db.execute("UPDATE analytical_agent_tasks SET status='queued',execution_token=NULL WHERE task_id=?", (task["task_id"],))
        with patch.object(live, "run_research_pipeline", side_effect=RuntimeError("boom")):
            execute_queued_research_task(task["task_id"])
        telemetry = live.agent_runtime_telemetry()
        self.assertEqual(len(telemetry["dead_letters"]), 1)
        self.assertEqual(telemetry["dead_letters"][0]["task_id"], task["task_id"])

    def test_supervisor_delegation_limits_and_provenance(self):
        parent = live.enqueue_live_research_task("worker_001", "volatility and risk research")
        with patch("app.quant_research.data.load_verified_history", side_effect=RuntimeError("offline")):
            delegated = live.supervisor_delegate(parent["task_id"], "volatility and risk research", max_subtasks=2)
        self.assertEqual(delegated["delegation_depth"], 1)
        self.assertLessEqual(len(delegated["subtasks"]), 2)
        self.assertTrue(all(s["agent_id"] != "worker_001" for s in delegated["subtasks"]))
        with self.assertRaises(live.AgentLiveError):
            live.supervisor_delegate(parent["task_id"], "deeper", depth=2)
        with live._connect() as db:
            db.execute("UPDATE analytical_agent_tasks SET status='completed' WHERE task_id=?", (parent["task_id"],))
        deep = live.supervisor_delegate(parent["task_id"], "deeper", depth=1)
        self.assertEqual(deep["delegation_depth"], 2)
        self.assertEqual(deep["subtasks"], [])

    def test_per_agent_concurrency_and_stale_recovery_diagnostics(self):
        task = live.enqueue_live_research_task(
            "worker_001", "concurrency check", data={"returns": _returns(60)},
            tools=["statistical_validation"], skills=["trader-scanner"],
            idempotency_key="concurrency-a",
        )
        with live._connect() as db:
            db.execute(
                "UPDATE analytical_agent_tasks SET status='running' WHERE task_id=?", (task["task_id"],)
            )
        self.assertFalse(execute_queued_research_task(task["task_id"]))
        with live._connect() as db:
            db.execute(
                "UPDATE analytical_agent_tasks SET status='queued',execution_token=NULL WHERE task_id=?", (task["task_id"],)
            )
        self.assertTrue(execute_queued_research_task(task["task_id"]))
        diag = live.live_task_diagnostics(task["task_id"])
        self.assertEqual(diag["status"], "completed")
        self.assertTrue(diag["live_events"])
        self.assertIsNone(diag["dead_letter"])
        stale_beat = live.record_heartbeat("worker_001", state="running", active_task_id=task["task_id"])
        with live._connect() as db:
            old = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
            db.execute("UPDATE agent_live_heartbeats SET heartbeat_at=? WHERE worker_id='worker_001'", (old,))
            db.execute(
                """INSERT INTO analytical_agent_tasks
                   (task_id,worker_id,task_type,status,input_json,result_json,brain_context_sha256,created_at,updated_at)
                   VALUES ('stale-live-task','worker_001','agent_live_research','running','{}','{}','x',?,?)""",
                (old, old),
            )
        recovery = live.recover_stale_live_workers(stale_after_seconds=45)
        self.assertIn("worker_001", recovery["stale_heartbeat_workers"])
        self.assertFalse(live.agent_runtime_telemetry("worker_001")["agents"][0]["heartbeat"]["online"])
        with live._connect() as db:
            row = db.execute("SELECT status FROM analytical_agent_tasks WHERE task_id='stale-live-task'").fetchone()
            self.assertEqual(row["status"], "queued")

    def test_skill_validation_records_license_and_dependencies(self):
        record = live.execute_skill("worker_001", "trader-scanner")
        self.assertEqual(record["status"], "EXECUTED")
        self.assertIn("license", record)
        self.assertIn("dependency_policy", record)
        self.assertIn("declared_tools", record)
        with patch("app.agent_live_runtime.load_skill", return_value={
            "content": "---\nname: bad\nlicense: MIT\ntools: shell, order\n---\nbody",
            "description": "bad", "mode": "research", "requires_external_tools": False,
        }):
            bad = live.execute_skill("worker_001", "trader-scanner")
        self.assertEqual(bad["status"], "FAILED")
        self.assertIn("prohibited tools", bad["reason"])

    def test_reverse_engineered_market_session_evidence(self):
        from app import agent_market_session

        chart = json.dumps({"chart": {"result": [{"meta": {
            "exchangeName": "NMS", "exchangeTimezoneName": "America/New_York",
            "currency": "USD", "regularMarketTime": 1798135201, "chartPreviousClose": 176.28,
        }}]}}).encode("utf-8")
        quote = json.dumps({"quoteResponse": {"result": [{"marketState": "CLOSED"}]}}).encode("utf-8")

        class _Resp:
            def __init__(self, body, set_cookie=None):
                self.body = body
                self.headers = {"Set-Cookie": [set_cookie]} if set_cookie else {}
            def read(self, _n):
                return self.body
            def __enter__(self):
                return self
            def __exit__(self, *_a):
                return False

        def fake_opener(request, *, timeout):
            url = request.full_url
            if "fc.yahoo.com" in url:
                return _Resp(b"ok", "A3=abc; Path=/")
            if "getcrumb" in url:
                return _Resp(b"crumb-token")
            if "/v7/finance/quote" in url:
                self.assertIn("crumb=crumb-token", url)
                return _Resp(quote)
            if "/v8/finance/chart" in url:
                return _Resp(chart)
            raise AssertionError(url)

        evidence = agent_market_session.market_session_evidence("AAPL", opener=fake_opener)
        self.assertEqual(evidence["status"], "OBSERVED")
        self.assertEqual(evidence["observed"]["exchange_name"], "NMS")
        self.assertEqual(evidence["observed"]["previous_close"], 176.28)
        self.assertEqual(evidence["market_state"], "CLOSED")
        self.assertEqual(evidence["market_state_classification"], "OBSERVED")
        self.assertEqual(evidence["provenance"]["provider"], "yahoo-us-equities")

        def blocked(request, *, timeout):
            if "getcrumb" in request.full_url:
                raise RuntimeError("HTTP 404 crumb blocked")
            return fake_opener(request, timeout=timeout)

        class _NoCacheLimiter:
            def call(self, _provider, _key, fn):
                return fn()

        with patch("app.provider_policy.LIMITER", _NoCacheLimiter()):
            degraded = agent_market_session.market_session_evidence(
                "AAPL", opener=blocked, allow_consent_fallback=False,
            )
        self.assertEqual(degraded["status"], "OBSERVED")
        self.assertEqual(degraded["market_state"], "UNAVAILABLE")
        self.assertEqual(degraded["market_state_classification"], "UNAVAILABLE")
        self.assertIn("RuntimeError", degraded["market_state_reason"])
        # CSRF consent fallback is attempted only when enabled; a blocked
        # consent endpoint still yields an explicit UNAVAILABLE state.
        with patch("app.provider_policy.LIMITER", _NoCacheLimiter()), \
             patch("app.agent_market_session._consent_cookie", side_effect=ValueError("consent blocked")):
            csrf_failed = agent_market_session.market_session_evidence(
                "AAPL", opener=blocked, allow_consent_fallback=True,
            )
        self.assertEqual(csrf_failed["market_state"], "UNAVAILABLE")
        self.assertIn("csrf strategy unavailable (ValueError)", csrf_failed["market_state_reason"])
        self.assertFalse(agent_market_session._yahoo_host("https://169.254.169.254/latest/meta-data"))
        self.assertTrue(agent_market_session._yahoo_host("https://query1.finance.yahoo.com/v1/test/getcrumb"))

    def test_bounded_cohort_activation(self):
        def fake_health(wid, **_kw):
            return {"worker_id": wid,
                    "status": "READY" if wid in ("worker_001", "worker_002") else "FAILED",
                    "duration_ms": 12.0, "error": None if wid != "worker_003" else "provider unavailable",
                    "last_task_id": f"task-{wid}"}
        with patch("app.agent_live_runtime.health_check_agent", side_effect=fake_health):
            result = live.activate_agent_cohort(limit=3, max_concurrency=2)
        self.assertEqual(result["cohort_size"], 3)
        self.assertEqual(result["ready_count"], 2)
        self.assertEqual(result["ready_agent_ids"], ["worker_001", "worker_002"])
        self.assertEqual(result["failed_count"], 1)
        self.assertEqual(result["results"][0]["worker_id"], "worker_001")
        with self.assertRaises(live.AgentLiveError):
            live.activate_agent_cohort(limit=21)
        with self.assertRaises(live.AgentLiveError):
            live.activate_agent_cohort(max_concurrency=9)

    def test_cross_specialist_collaboration_and_skill_usage(self):
        from tests.test_capacity_calibration import _dataset
        with patch("app.quant_research.data.load_verified_history", side_effect=lambda **kw: _dataset(n=50, seed=len(kw.get("symbol", "")))):
            result = live.run_collaborative_research(
                "compare volatility evidence across specialists",
                specialist_ids=["worker_001", "worker_005", "worker_010"],
                data={"symbol": "AAPL", "market_group": "us", "limit": 40},
                max_concurrency=2,
            )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(result["specialist_outputs"]), 3)
        self.assertTrue(all(o["task_id"] and o["claimed"] for o in result["specialist_outputs"]))
        self.assertTrue(all(o["skills_used"] for o in result["specialist_outputs"]))
        self.assertTrue(result["collaboration_brief"]["finding_comparisons"])
        self.assertEqual(result["validation"]["status"], "completed")
        self.assertEqual(result["validation"]["evaluation_status"], "evaluated")
        self.assertEqual(result["validation"]["result"]["evaluation_type"], "deterministic_research_traceability_check")
        self.assertGreaterEqual(result["final_synthesis"]["confirmed_observations"], 2)
        self.assertGreaterEqual(result["final_synthesis"]["unavailable_input_count"], 1)
        self.assertIn("consensus is not proof", result["final_synthesis"]["finding"].lower())

    def test_skill_usage_and_reliability_timeout_duplicate_provider_failure(self):
        record = live.execute_skill("worker_001", "trader-scanner")
        self.assertEqual(record["validation"]["status"], "PASSED")
        self.assertEqual(record["output"]["content_sha256"], record["content_sha256"])
        data = {"returns": _returns(60)}
        t = live.enqueue_live_research_task(
            "worker_001", "skill usage and reliability", data=data,
            tools=["statistical_validation"], skills=["trader-scanner"],
            idempotency_key="reliability-1", timeout_seconds=1,
        )
        duplicate = live.enqueue_live_research_task(
            "worker_001", "skill usage and reliability", data=data,
            tools=["statistical_validation"], skills=["trader-scanner"],
            idempotency_key="reliability-1", timeout_seconds=1,
        )
        self.assertEqual(t["task_id"], duplicate["task_id"])
        self.assertTrue(duplicate["duplicate_suppressed"])
        # Timeout enforced inside pipeline before persistence.
        with patch("app.agent_live_runtime.run_research_pipeline", side_effect=TimeoutError("execution budget")):
            self.assertTrue(execute_queued_research_task(t["task_id"]))
        self.assertEqual(get_research_task(t["task_id"])["status"], "failed")
        self.assertEqual(get_research_task(t["task_id"])["result"]["error_type"], "TimeoutError")
        # Run cleanly once with real skill usage.
        with live._connect() as db:
            db.execute("UPDATE analytical_agent_tasks SET status='queued',execution_token=NULL WHERE task_id=?", (t["task_id"],))
        self.assertTrue(execute_queued_research_task(t["task_id"]))
        result = get_research_task(t["task_id"])["result"]
        self.assertEqual(result["skill_usage"]["skills_assigned"], ["trader-scanner"])
        self.assertEqual(result["skill_usage"]["skills_loaded"], ["trader-scanner"])
        self.assertEqual(result["skill_usage"]["skills_used"], ["trader-scanner"])
        self.assertEqual(result["skill_usage"]["validation"]["trader-scanner"]["status"], "PASSED")
        self.assertIsNotNone(result["skill_usage"]["outputs"]["trader-scanner"])
        # Concurrent bounded submissions for distinct agents execute independently.
        tasks = [
            live.enqueue_live_research_task(
                wid, "concurrent bounded research", data={"returns": _returns(50, seed=idx)},
                tools=[live.validate_tool_permissions(wid, None)[0]],
                skills=[live.validate_skill_permissions(wid, None)[0]],
                idempotency_key=f"concurrent-{idx}",
            )
            for idx, wid in enumerate(("worker_001", "worker_002", "worker_003"))
        ]
        with __import__("concurrent.futures", fromlist=["ThreadPoolExecutor"]).ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(execute_queued_research_task, [x["task_id"] for x in tasks]))
        self.assertEqual(outcomes, [True, True, True])
        self.assertTrue(all(get_research_task(x["task_id"])["status"] == "completed" for x in tasks))

    def test_no_trading_permissions_on_templates(self):
        for worker in live.WORKERS.values():
            self.assertFalse(worker["permission_profile"]["broker_execution"])
            self.assertFalse(worker["permission_profile"]["tool_execution"])


class AgentLiveApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(self._tmp.name, "api_live.db")})
        self.env.start()
        self.client = TestClient(app)

    def tearDown(self):
        self.env.stop()
        self._tmp.cleanup()

    def test_telemetry_and_skill_execution_endpoints(self):
        res = self.client.get("/api/agent-live/telemetry?limit=5")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["registered_agent_profiles"], 550)
        self.assertEqual(res.json()["status_counts"]["REGISTERED"], 550)
        skills = self.client.get("/api/agent-live/skills")
        self.assertEqual(skills.status_code, 200)
        self.assertEqual(skills.json()["executed_count"], 0)

    def test_task_submit_dispatch_and_auth_fail_closed(self):
        payload = {"worker_id": "worker_001", "brief": "supplied research",
                   "data": {"returns": _returns(60)},
                   "tools": ["statistical_validation"], "skills": ["trader-scanner"]}
        res = self.client.post("/api/agent-live/tasks", json=payload)
        self.assertEqual(res.status_code, 202)
        self.assertEqual(res.json()["status"], "queued")
        dispatched = self.client.post("/api/agent-live/tasks/dispatch", json={"limit": 5, "max_concurrency": 2})
        self.assertEqual(dispatched.status_code, 200)
        self.assertEqual(dispatched.json()["dispatched"], 1)
        detail = self.client.get(f"/api/agent-live/tasks/{res.json()['task_id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["status"], "completed")
        bad = self.client.post("/api/agent-live/tasks", json={**payload, "tools": ["unauthorized_tool"]})
        self.assertEqual(bad.status_code, 400)
        token = "live" * 12
        with patch.dict(os.environ, {"API_AUTH_REQUIRED": "true", "API_AUTH_TOKEN": token}):
            denied = self.client.post("/api/agent-live/tasks", json=payload)
            self.assertIn(denied.status_code, (401, 403))
            self.assertNotIn(token, denied.text)
            viewer_denied = self.client.post("/api/agent-live/workers/worker_001/heartbeat", json={"state": "running"})
            self.assertIn(viewer_denied.status_code, (401, 403))
            read_denied = self.client.get("/api/agent-live/telemetry")
            self.assertIn(read_denied.status_code, (401, 403))
            recover_denied = self.client.post("/api/agent-live/recover")
            self.assertIn(recover_denied.status_code, (401, 403))
            ok = self.client.get("/api/agent-live/telemetry", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(ok.status_code, 200)
            diag = self.client.get(f"/api/agent-live/tasks/{res.json()['task_id']}/diagnostics",
                                   headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(diag.status_code, 200)
            self.assertEqual(diag.json()["status"], "completed")
            # Deployment bearer is intentionally viewer-only; analyst actions
            # require an authenticated user session with the analyst role.
            viewer_write = self.client.post("/api/agent-live/recover",
                                            headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(viewer_write.status_code, 403)
            self.assertNotIn(token, viewer_write.text)
            cohort_denied = self.client.post("/api/agent-live/activate/cohort", json={"limit": 1})
            self.assertIn(cohort_denied.status_code, (401, 403))
            viewer_cohort = self.client.post("/api/agent-live/activate/cohort", json={"limit": 1},
                                             headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(viewer_cohort.status_code, 403)
            self.assertNotIn(token, viewer_cohort.text)
        bound = self.client.post("/api/agent-live/activate/cohort", json={"limit": 99})
        self.assertEqual(bound.status_code, 422)


if __name__ == "__main__":
    unittest.main()
