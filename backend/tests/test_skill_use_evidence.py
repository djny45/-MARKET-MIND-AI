import unittest

from app.skill_use_evidence import validate_skill_use_evidence


class SkillUseEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.loaded = [{
            "skill_id": "qlib-research",
            "content": (
                "Use chronological train/validation/test splits; fit preprocessing "
                "on training data only. Check look-ahead leakage before interpreting results."
            ),
        }]
        self.excerpt = (
            "Use chronological train/validation/test splits; fit preprocessing "
            "on training data only."
        )

    def test_missing_report_is_not_reported_not_failed(self):
        result = validate_skill_use_evidence(
            loaded_skills=self.loaded, model_report=None
        )
        self.assertEqual(result["status"], "not_reported")
        self.assertFalse(result["model_claimed"])
        self.assertFalse(result["deterministically_supported"])

    def test_exact_loaded_excerpt_is_supported_but_review_remains_pending(self):
        result = validate_skill_use_evidence(
            loaded_skills=self.loaded,
            model_report={"claims": [{
                "skill_id": "qlib-research", "evidence": self.excerpt,
            }]},
        )
        self.assertEqual(result["status"], "deterministically_supported")
        self.assertTrue(result["model_claimed"])
        self.assertTrue(result["deterministically_supported"])
        self.assertFalse(result["independently_reviewed"])
        self.assertEqual(result["review_status"], "pending_independent_review")

    def test_unloaded_skill_claim_is_rejected(self):
        result = validate_skill_use_evidence(
            loaded_skills=self.loaded,
            model_report={"claims": [{
                "skill_id": "freqtrade-backtest-research", "evidence": self.excerpt,
            }]},
        )
        self.assertEqual(result["status"], "unsupported")
        self.assertEqual(
            result["rejected_claims"][0]["reason"], "skill_not_loaded"
        )

    def test_paraphrase_is_not_misrepresented_as_exact_evidence(self):
        result = validate_skill_use_evidence(
            loaded_skills=self.loaded,
            model_report={"claims": [{
                "skill_id": "qlib-research",
                "evidence": "Use chronological splits and fit transformations on training data only.",
            }]},
        )
        self.assertFalse(result["deterministically_supported"])
        self.assertEqual(
            result["rejected_claims"][0]["reason"],
            "evidence_not_exact_loaded_excerpt",
        )

    def test_invalid_limits_and_duplicate_loaded_ids_fail_closed(self):
        with self.assertRaises(ValueError):
            validate_skill_use_evidence(
                loaded_skills=self.loaded * 6, model_report=None
            )
        with self.assertRaises(ValueError):
            validate_skill_use_evidence(
                loaded_skills=self.loaded * 2, model_report=None
            )
        with self.assertRaises(ValueError):
            validate_skill_use_evidence(
                loaded_skills=self.loaded,
                model_report={"claims": [{}] * 21},
            )


if __name__ == "__main__":
    unittest.main()
