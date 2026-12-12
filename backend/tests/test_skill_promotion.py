import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.skill_integrity import audit_reference_skills
from app.skill_promotion import (
    PromotionEngine,
    compatibility_report,
    get_skill_version,
    promotion_status_summary,
)


class PromotionEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.audit = Path(self.tmp.name) / "promo.jsonl"
        with patch("app.skill_promotion.PROMOTION_AUDIT_LOG", self.audit):
            self.engine = PromotionEngine()
        self.reference_id = audit_reference_skills()["entries"][0]["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_scores_report_statuses(self):
        self.assertEqual(self.engine.score_skill("autohedge-agent-analysis").status, "production_ready")
        self.assertIn(self.engine.score_skill(self.reference_id).status, ("reference_only", "retired"))
        scores = {score.skill_id: score for score in self.engine.score_all()}
        self.assertIn("autohedge-agent-analysis", scores)
        self.assertIn(self.reference_id, scores)

    def test_generate_top_proposals(self):
        proposals = self.engine.generate_top_proposals(limit=5)
        self.assertTrue(proposals)
        for proposal in proposals:
            self.assertEqual(proposal.status, "pending_review")
            self.assertTrue(proposal.id.startswith("promo-"))
            self.assertEqual(proposal.current_status, "reference_only")
            self.assertEqual(proposal.target_status, "production_ready")
        proposal = self.engine.generate_proposal(self.reference_id)
        self.assertIn(proposal.skill_id, {p.skill_id for p in proposals + [proposal]})
        self.assertEqual(proposal.current_status, "reference_only")

    def test_proposal_lifecycle_requires_review_approval(self):
        proposals = self.engine.generate_top_proposals(limit=1)
        if not proposals:
            self.skipTest("no reference candidates available")
        proposal = proposals[0]
        approved = self.engine.approve(proposal.id, "operator-1", "operator")
        self.assertEqual(approved.status, "approved")
        self.assertEqual(approved.reviewer, "operator-1")
        with self.assertRaises(ValueError):
            self.engine.approve(proposal.id, "operator-2", "operator")
        rolled = self.engine.rollback(proposal.id, "operator-1", "regression")
        self.assertEqual(rolled.status, "rejected")
        with self.assertRaises(ValueError):
            self.engine.rollback(proposal.id, "operator-1", "again")

    def test_approve_rejects_non_reviewer_roles(self):
        proposals = self.engine.generate_top_proposals(limit=1)
        for role in ("viewer", "analyst"):
            with self.assertRaises(ValueError):
                self.engine.approve(proposals[0].id, "user", role)

    def test_summary_and_audit_are_consistent(self):
        summary = promotion_status_summary(self.engine)
        self.assertEqual(summary["total"], len(self.engine.list_proposals()))
        record_count = sum(1 for _ in self.audit.open()) if self.audit.is_file() else 0
        self.assertEqual(record_count, summary["total"])

    def test_compatibility_report(self):
        report = compatibility_report()
        self.assertEqual(report["overlap"], [])
        self.assertTrue(report["compatible"])
        self.assertEqual(report["catalog_count"], 326)

    def test_versions(self):
        self.assertEqual(get_skill_version("autohedge-agent-analysis"), "1.0.0")
        self.assertEqual(get_skill_version(self.reference_id, set()), "0.1.0")

    def test_approve_first_of_two_proposals_leaves_second_untouched(self):
        # Regression: decisions must replace the matched proposal, not the
        # last element of the events list.
        proposals = self.engine.generate_top_proposals(limit=2)
        if len(proposals) < 2:
            self.skipTest("need two reference candidates")
        first, second = proposals[0], proposals[1]
        self.engine.approve(first.id, "operator-1", "operator")
        by_id = {p.id: p for p in self.engine.list_proposals()}
        self.assertEqual(by_id[first.id].status, "approved")
        self.assertEqual(by_id[second.id].status, "pending_review")

    def _fake_engine(self):
        catalog = {"ids": [], "issues": []}
        reference = {"entries": [{"id": "skill-x"}], "issues": []}
        return PromotionEngine(catalog_audit=catalog, reference_audit=reference), catalog, reference

    def test_monitor_rolls_back_when_score_regresses(self):
        engine, catalog, reference = self._fake_engine()
        with patch("app.skill_promotion.PROMOTION_AUDIT_LOG", self.audit):
            engine._audit_path = self.audit
            proposal = engine.generate_proposal("skill-x")
            engine.approve(proposal.id, "operator-1", "operator")
            # Degrade: three integrity issues drop the score by 15.
            reference["issues"] = [{"id": "skill-x"}] * 3
            result = engine.monitor_promotions(score_drop_threshold=10)
        self.assertEqual(result["approved_checked"], 1)
        self.assertEqual(result["rolled_back_count"], 1)
        self.assertEqual(result["rolled_back"][0]["proposal_id"], proposal.id)
        self.assertEqual(engine.list_proposals()[0].status, "rejected")

    def test_monitor_noop_without_regression_and_idempotent(self):
        engine, catalog, reference = self._fake_engine()
        with patch("app.skill_promotion.PROMOTION_AUDIT_LOG", self.audit):
            engine._audit_path = self.audit
            proposal = engine.generate_proposal("skill-x")
            engine.approve(proposal.id, "operator-1", "operator")
            clean = engine.monitor_promotions(score_drop_threshold=10)
            self.assertEqual(clean["rolled_back_count"], 0)
            self.assertEqual(engine.list_proposals()[0].status, "approved")
            reference["entries"] = []  # status falls to retired
            rolled = engine.monitor_promotions(score_drop_threshold=10)
            self.assertEqual(rolled["rolled_back_count"], 1)
            again = engine.monitor_promotions(score_drop_threshold=10)
            self.assertEqual(again["approved_checked"], 0)
            self.assertEqual(again["rolled_back_count"], 0)

    def test_monitor_validates_threshold(self):
        engine, _, _ = self._fake_engine()
        for bad in (0, 51, True, "10"):
            with self.assertRaises(ValueError):
                engine.monitor_promotions(score_drop_threshold=bad)


if __name__ == "__main__":
    unittest.main()
