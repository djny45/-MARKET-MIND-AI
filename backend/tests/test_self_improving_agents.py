"""Tests for self-aware, self-learning, self-auditing, skill-routed,
and classical-simulation quantum research agents.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.agent_self_audit import audit_research_result, latest_agent_self_audit, run_agent_self_audit
from app.agent_self_learning import (
    build_agent_self_model,
    create_improvement_proposal,
    get_approved_lessons,
    get_track_record,
    list_improvement_proposals,
    register_research_claim,
    review_improvement_proposal,
    score_pending_claims,
)
from app.agent_skill_router import discover_skill_registry, route_skills_for_task
from app.analytical_agent_tasks import enqueue_research_task, execute_queued_research_task, get_research_task
from app.main import app
from app.operational_telemetry import reconcile_agent_telemetry
from app.quantum_research import (
    METHODOLOGY_LABEL,
    quantum_amplitude_estimation_option_price,
    quantum_qubo_portfolio_optimize,
)


class SkillRouterTests(unittest.TestCase):
    def test_discovers_owner_skills_excludes_broker_and_strips_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            wf = Path(tmp)
            (wf / "trader-scanner").mkdir()
            (wf / "trader-scanner" / "SKILL.md").write_text(
                "---\nname: trader-scanner\ndescription: Scan market charts for technical setups and breakouts\n---\nBody\n",
                encoding="utf-8",
            )
            (wf / "trader-broker").mkdir()
            (wf / "trader-broker" / "SKILL.md").write_text(
                "---\nname: trader-broker\ndescription: Place brokerage orders\n---\nBody\n",
                encoding="utf-8",
            )
            (wf / "trader-risk").mkdir()
            (wf / "trader-risk" / "SKILL.md").write_text(
                "---\nname: trader-risk\ndescription: Risk check drawdown rules sk-1234567890abcdefghijklmnop\n---\nBody\n",
                encoding="utf-8",
            )

            reg = discover_skill_registry(workflows_dir=wf, include_repo_playbooks=False)
            names = [s["name"] for s in reg]
            self.assertIn("trader-scanner", names)
            self.assertIn("trader-risk", names)
            self.assertNotIn("trader-broker", names)
            risk = next(s for s in reg if s["name"] == "trader-risk")
            self.assertNotIn("sk-1234567890", risk["description"])

            routed = route_skills_for_task(
                brief="Scan NIFTY 50 chart breakouts and technical setups",
                department="Technical Analysis",
                max_skills=2,
                workflows_dir=wf,
                include_repo_playbooks=False,
            )
            sel = routed["selected_skills"]
            self.assertGreaterEqual(len(sel), 1)
            self.assertLessEqual(len(sel), 2)
            self.assertEqual(sel[0]["name"], "trader-scanner")


class SelfAuditTests(unittest.TestCase):
    def test_compliant_result_passes_all_six_checks(self):
        result = {
            "agent_id": "worker_001",
            "brief": "Analyze NIFTY 50 daily bars",
            "result_mode": "shared_core_synthesis",
            "shared_core_result": {
                "status": "completed",
                "summary": (
                    "Source: Yahoo Finance daily bars as of 2026-12-29 15:50 IST. "
                    "Findings show NIFTY 50 closed at 24010. "
                    "Limitations: historical snapshot only; uncertainty remains high."
                ),
            },
            "uncertainty": "Bounded to supplied snapshot.",
            "missing_evidence": [],
        }
        audit = audit_research_result(result, task_input={"brief": "Analyze NIFTY 50", "data": {"as_of": "2026-12-29"}})
        self.assertTrue(audit["passed"], audit)
        self.assertEqual(audit["failed_checks"], [])

    def test_flags_execution_language_simulated_data_and_missing_citations(self):
        result = {
            "agent_id": "worker_001",
            "brief": "Buy now",
            "result_mode": "shared_core_synthesis",
            "shared_core_result": {
                "status": "completed",
                "summary": "Using demo placeholder data, place order to buy 100 shares immediately.",
            },
        }
        audit = audit_research_result(result, task_input={"brief": "Buy now", "data": None})
        self.assertFalse(audit["passed"])
        self.assertIn("no_simulated_data", audit["failed_checks"])
        self.assertIn("no_execution_language", audit["failed_checks"])
        self.assertIn("sources_cited", audit["failed_checks"])
        self.assertIn("data_freshness_stated", audit["failed_checks"])
        self.assertIn("limitations_stated", audit["failed_checks"])


class SelfLearningAndSelfModelTests(unittest.TestCase):
    def test_claim_scoring_track_record_and_human_reviewed_proposals(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "test.db"
            t0 = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)

            c_dir = register_research_claim(
                worker_id="worker_001",
                symbol="^NSEI",
                claim_type="direction",
                expected_direction="up",
                baseline_price=24000.0,
                horizon_hours=24,
                created_at=t0,
                db_path=db,
            )
            c_lvl = register_research_claim(
                worker_id="worker_001",
                symbol="AAPL",
                claim_type="level",
                target_level=250.0,
                horizon_hours=24,
                created_at=t0,
                db_path=db,
            )
            c_missing = register_research_claim(
                worker_id="worker_001",
                symbol="UNKN",
                claim_type="direction",
                expected_direction="down",
                baseline_price=100.0,
                horizon_hours=24,
                created_at=t0,
                db_path=db,
            )

            # Before horizon passes: stays pending
            early = score_pending_claims(
                worker_id="worker_001",
                now=t0 + timedelta(hours=2),
                price_fetcher=lambda _s: None,
                db_path=db,
            )
            self.assertEqual(early["scored_count"], 0)
            self.assertEqual(early["still_pending_count"], 3)

            # After horizon passes: real supplied observations score 2, missing provider -> unscorable
            late = score_pending_claims(
                worker_id="worker_001",
                now=t0 + timedelta(hours=30),
                realized_prices={
                    "^NSEI": {"price": 24300.0, "source": "yahoo_finance"},
                    "AAPL": {"price": 250.0, "source": "yahoo_finance"},
                },
                price_fetcher=lambda _s: None,
                db_path=db,
            )
            self.assertEqual(late["scored_count"], 2)
            self.assertEqual(late["unscorable_count"], 1)

            track = get_track_record(worker_id="worker_001", db_path=db)
            self.assertEqual(track["scored_claims"], 2)
            self.assertEqual(track["unscorable_claims"], 1)
            self.assertEqual(track["calibration_score"], 1.0)

            # Proposals require explicit human approval
            prop = create_improvement_proposal(
                worker_id="worker_001",
                title="Require explicit NSE session timestamp",
                lesson_summary="Two tasks omitted IST session close time.",
                proposed_adjustment="Always state IST session close timestamp in Findings.",
                db_path=db,
            )
            self.assertEqual(prop["status"], "pending_review")
            self.assertFalse(prop["auto_apply"])
            self.assertEqual(get_approved_lessons("worker_001", db_path=db), [])

            reviewed = review_improvement_proposal(
                prop["proposal_id"],
                decision="approved",
                reviewer="yogesh_nayak",
                review_note="Approved for research context.",
                db_path=db,
            )
            self.assertEqual(reviewed["status"], "approved")
            self.assertFalse(reviewed["code_modified"])
            lessons = get_approved_lessons("worker_001", db_path=db)
            self.assertEqual(len(lessons), 1)
            self.assertEqual(lessons[0]["proposal_id"], prop["proposal_id"])

            # Cannot review same proposal twice
            with self.assertRaises(ValueError):
                review_improvement_proposal(
                    prop["proposal_id"], decision="rejected", reviewer="yogesh_nayak", db_path=db
                )

            # Self-model reflects persisted records honestly
            self_model = build_agent_self_model("worker_001", db_path=db)
            self.assertEqual(self_model["agent_id"], "worker_001")
            self.assertEqual(self_model["track_record"]["calibration_score"], 1.0)
            self.assertEqual(self_model["governance"]["approved_lessons_count"], 1)
            self.assertFalse(self_model["governance"]["auto_self_modification"])
            self.assertTrue(self_model["research_only"])
            self.assertFalse(self_model["broker_execution"])


class EndToEndTaskAndApiTests(unittest.TestCase):
    def test_task_execution_routes_skills_audits_and_surfaces_in_telemetry(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "e2e.db"
            fake_synth = {
                "status": "completed",
                "provider": "ollama",
                "model": "qwen2.5:1.5b",
                "summary": (
                    "Source: Yahoo Finance snapshot as of 2026-12-29 15:50 IST. "
                    "NIFTY 50 closed at 24010. Limitations: historical snapshot only; "
                    "execution is out of scope."
                ),
            }
            with patch.dict(os.environ, {"MARKET_MIND_DB": str(db)}):
                with patch("app.analytical_agent_tasks.synthesize_research", return_value=fake_synth):
                    enq = enqueue_research_task(
                        "worker_001",
                        "Quantum trading research scan on NIFTY 50 breakout setups",
                        {"source": "Yahoo Finance", "as_of": "2026-12-29 15:50 IST", "close": 24010},
                    )
                    ran = execute_queued_research_task(enq["task_id"])
                    self.assertTrue(ran)

                task = get_research_task(enq["task_id"])
                res = task["result"]
                self.assertIn("self_audit", res)
                self.assertTrue(res["self_audit"]["passed"], res["self_audit"])
                self.assertIn("uncertainty", res)
                self.assertIn("missing_evidence", res)
                self.assertIn("skills_used", res)
                self.assertIn("execution_scope_notice", res)

                # Periodic self-audit persists to DB
                pa = run_agent_self_audit("worker_001", limit=5, db_path=db)
                self.assertEqual(pa["tasks_audited"], 1)
                self.assertEqual(pa["passed_count"], 1)
                self.assertIsNotNone(latest_agent_self_audit("worker_001", db_path=db))

                # Telemetry surfaces audit status and skills used
                telem = reconcile_agent_telemetry(worker_id="worker_001", db_path=db)
                ot = telem["agents"][0]["operational_telemetry"]
                self.assertEqual(ot["latest_audit_status"], "passed")
                self.assertEqual(ot["latest_audit_failed_checks"], [])
                self.assertIsInstance(ot["latest_skills_used"], list)

                # API endpoints return valid payloads
                client = TestClient(app)
                r_self = client.get("/api/analytical-agents/worker_001/self")
                self.assertEqual(r_self.status_code, 200)
                body = r_self.json()
                self.assertEqual(body["health"], "healthy")
                self.assertEqual(body["task_stats"]["llm_results_count"], 1)
                self.assertEqual(body["audit_summary"]["latest_audit_status"], "passed")

                r_skills = client.get("/api/analytical-agents/skills/route", params={"brief": "scan chart breakout", "department": "Technical Analysis"})
                self.assertEqual(r_skills.status_code, 200)
                self.assertEqual(r_skills.json()["policy"], "task_scoped_relevant_skills_only")


class QuantumResearchTests(unittest.TestCase):
    def test_qubo_qaoa_and_simulated_annealing_on_real_price_series(self):
        assets = [
            {"symbol": "^NSEI", "closes": [23800, 23850, 23910, 23890, 24010], "source": "yahoo", "as_of": "2026-12-29"},
            {"symbol": "^BSESN", "closes": [78500, 78600, 78720, 78680, 78900], "source": "yahoo", "as_of": "2026-12-29"},
            {"symbol": "BTCUSD", "closes": [47900, 48100, 48050, 48200, 48247], "source": "kraken", "as_of": "2026-12-29"},
            {"symbol": "AAPL", "closes": [248.0, 249.5, 251.0, 250.2, 252.1], "source": "yahoo", "as_of": "2026-12-29"},
        ]
        qaoa = quantum_qubo_portfolio_optimize(assets, max_selected=2, method="qaoa_statevector", p_layers=1)
        self.assertEqual(qaoa["methodology_label"], METHODOLOGY_LABEL)
        self.assertFalse(qaoa["quantum_hardware_used"])
        self.assertTrue(qaoa["research_only"])
        self.assertFalse(qaoa["broker_execution"])
        self.assertFalse(qaoa["simulated_fills"])
        self.assertAlmostEqual(sum(qaoa["research_weights"].values()), 1.0, places=4)
        self.assertGreaterEqual(len(qaoa["selected_symbols"]), 1)

        sa = quantum_qubo_portfolio_optimize(assets, max_selected=2, method="simulated_annealing", seed=7)
        self.assertEqual(sa["solver_method"], "simulated_annealing")
        self.assertAlmostEqual(sum(sa["research_weights"].values()), 1.0, places=4)

    def test_qae_option_pricing_matches_black_scholes_within_bound(self):
        res = quantum_amplitude_estimation_option_price(
            spot=100.0,
            strike=100.0,
            rate=0.05,
            volatility=0.2,
            time_to_expiry=1.0,
            option_type="call",
            num_qubits=6,
            source="yahoo_finance",
            as_of="2026-12-29",
        )
        self.assertEqual(res["methodology_label"], METHODOLOGY_LABEL)
        self.assertFalse(res["quantum_hardware_used"])
        self.assertTrue(res["research_only"])
        self.assertFalse(res["broker_execution"])
        self.assertLess(res["abs_error_vs_bs"], 1.0)
        self.assertGreater(res["qae_price"], 0.0)


if __name__ == "__main__":
    unittest.main()
