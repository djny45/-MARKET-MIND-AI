import unittest

from app.main import ResearchQualityEvaluationRequest, evaluate_research_quality


class ResearchQualityApiTests(unittest.TestCase):
    def test_endpoint_returns_traceability_metrics(self):
        request = ResearchQualityEvaluationRequest(
            draft="Some claim; limitation: source meaning is not verified.",
            claims=[{"text": "Example claim", "source_refs": ["ref-a"]}],
            source_registry=[{"source_id": "ref-a"}],
        )
        result = evaluate_research_quality(request)
        self.assertEqual(result["evaluation_type"], "deterministic_research_traceability_check")
        self.assertEqual(result["metrics"]["known_source_reference_coverage"], 1.0)

    def test_endpoint_translates_invalid_evaluation_to_http_400(self):
        request = ResearchQualityEvaluationRequest(
            draft="   ",
            claims=[],
            source_registry=[],
        )
        with self.assertRaises(Exception) as raised:
            evaluate_research_quality(request)
        self.assertEqual(getattr(raised.exception, "status_code", None), 400)



    def test_citation_audit_endpoint_checks_exact_excerpt_traceability(self):
        from app.main import ResearchCitationAuditRequest, audit_research_synthesis_citations
        request = ResearchCitationAuditRequest(
            claims=[{"text": "Claim.", "citations": [
                {"source_id": "src-a", "excerpt": "matched quote"}
            ]}],
            source_registry=[{"source_id": "src-a", "text": "A matched quote is present."}],
        )
        result = audit_research_synthesis_citations(request)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["metrics"]["claim_citation_coverage"], 1.0)

    def test_citation_audit_endpoint_returns_400_for_duplicate_source_ids(self):
        from fastapi import HTTPException
        from app.main import ResearchCitationAuditRequest, audit_research_synthesis_citations
        request = ResearchCitationAuditRequest(
            claims=[],
            source_registry=[{"source_id": "dup"}, {"source_id": "dup"}],
        )
        with self.assertRaises(HTTPException) as raised:
            audit_research_synthesis_citations(request)
        self.assertEqual(raised.exception.status_code, 400)

    def test_prepare_synthesis_review_endpoint_returns_packet_without_auto_approval(self):
        from app.main import ResearchQualityEvaluationRequest, prepare_research_synthesis_review
        request = ResearchQualityEvaluationRequest(
            draft="Draft claim with limitation: not independently verified.",
            claims=[{"text": "Claim", "source_refs": ["source-a"]}],
            source_registry=[{"source_id": "source-a"}],
        )
        result = prepare_research_synthesis_review(request)
        self.assertEqual(result["packet_type"], "evidence_aware_synthesis_review_packet")
        self.assertEqual(result["review_status"], "pending_human_decision")
        self.assertEqual(result["reference_gate"]["status"], "passed")
        self.assertFalse(result["auto_approval"])

    def test_prepare_synthesis_review_endpoint_rejects_overlong_draft(self):
        from fastapi import HTTPException
        from app.main import ResearchQualityEvaluationRequest, prepare_research_synthesis_review
        request = ResearchQualityEvaluationRequest(
            draft="x" * 8001, claims=[], source_registry=[],
        )
        with self.assertRaises(HTTPException) as raised:
            prepare_research_synthesis_review(request)
        self.assertEqual(raised.exception.status_code, 400)

    def test_evidence_audit_api_returns_grouping_and_disagreement_candidates(self):
        from app.main import ResearchEvidenceAuditRequest, research_evidence_audit

        request = ResearchEvidenceAuditRequest(
            claims=[
                {"text": "Support", "claim_key": "api-claim", "stance": "supports",
                 "source_refs": ["source-a"]},
                {"text": "Contradict", "claim_key": "api-claim", "stance": "contradicts",
                 "source_refs": ["source-b"]},
            ],
            source_registry=[
                {"source_id": "source-a", "url": "https://alpha.example/article"},
                {"source_id": "source-b", "url": "https://beta.example/article"},
            ],
        )
        result = research_evidence_audit(request)
        self.assertEqual(result["audit_type"], "conservative_evidence_traceability_and_disagreement_audit")
        self.assertEqual(result["metrics"]["claim_disagreement_candidate_count"], 1)
        self.assertEqual(result["disagreement_candidates"][0]["status"], "human_review_required")

    def test_evidence_audit_api_translates_invalid_payload_to_http_400(self):
        from fastapi import HTTPException
        from app.main import ResearchEvidenceAuditRequest, research_evidence_audit

        request = ResearchEvidenceAuditRequest(
            claims=[{"text": "Claim", "claim_key": "k", "stance": "unsupported"}],
            source_registry=[],
        )
        with self.assertRaises(HTTPException) as raised:
            research_evidence_audit(request)
        self.assertEqual(raised.exception.status_code, 400)

    def test_task_quality_endpoint_returns_not_evaluated_for_valid_task(self):
        import os
        import tempfile
        from unittest.mock import patch
        from app.analytical_agent_tasks import enqueue_research_task
        from app.main import analytical_agent_task_quality_evaluation
        with tempfile.TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(temp, "quality.sqlite")}):
                queued = enqueue_research_task("worker_018", "No quality eval")
                result = analytical_agent_task_quality_evaluation(queued["task_id"])
                self.assertEqual(result["status"], "not_evaluated")
                self.assertEqual(result["task_id"], queued["task_id"])

    def test_task_quality_endpoint_returns_404_for_unknown_task(self):
        from fastapi import HTTPException
        from app.main import analytical_agent_task_quality_evaluation
        with self.assertRaises(HTTPException) as raised:
            analytical_agent_task_quality_evaluation("missing-task")
        self.assertEqual(raised.exception.status_code, 404)


    def test_offline_benchmark_api_returns_deterministic_metrics(self):
        from app.main import ResearchBenchmarkRequest, run_research_benchmark
        request = ResearchBenchmarkRequest(cases=[{
            "case_id": "api-fixture",
            "draft": "Synthetic fixture; limitation noted.",
            "claims": [{"text": "Fixture claim", "source_refs": ["fixture-ref"]}],
            "source_registry": [{"source_id": "fixture-ref"}],
        }])
        first = run_research_benchmark(request)
        second = run_research_benchmark(request)
        self.assertEqual(first["benchmark_id"], second["benchmark_id"])
        self.assertEqual(first["aggregate_metrics"]["known_source_reference_coverage"]["mean"], 1.0)
        self.assertIn("does not fetch live data", first["limitations"][0])


    def test_benchmark_api_reports_baseline_regression(self):
        from app.main import ResearchBenchmarkRequest, run_research_benchmark
        cases = [{
            "case_id": "regression-fixture",
            "draft": "Synthetic fixture with a source reference.",
            "claims": [{"text": "Fixture claim", "source_refs": ["unknown-ref"]}],
            "source_registry": [{"source_id": "known-ref"}],
        }]
        request = ResearchBenchmarkRequest(
            cases=cases,
            baseline={"metrics": {
                "claim_reference_coverage": 1.0,
                "known_source_reference_coverage": 1.0,
            }},
            regression_threshold=0.05,
        )
        result = run_research_benchmark(request)
        self.assertEqual(result["regression_summary"]["status"], "regression_detected")
        self.assertEqual(
            result["regression_summary"]["items"][0]["metric"],
            "known_source_reference_coverage",
        )
        self.assertAlmostEqual(
            result["regression_summary"]["items"][0]["delta"], -1.0
        )

    def test_benchmark_api_rejects_out_of_range_regression_threshold(self):
        from pydantic import ValidationError
        from app.main import ResearchBenchmarkRequest
        with self.assertRaises(ValidationError):
            ResearchBenchmarkRequest(cases=[{"case_id": "x"}], regression_threshold=1.5)


    def test_benchmark_api_exposes_baseline_regression_summary(self):
        from app.main import ResearchBenchmarkRequest, run_research_benchmark
        baseline = {"metrics": {
            "claim_reference_coverage": 1.0,
            "known_source_reference_coverage": 1.0,
        }}
        request = ResearchBenchmarkRequest(
            cases=[{
                "case_id": "baseline-regression-fixture",
                "draft": "Fixture only; source structure is evaluated.",
                "claims": [{"text": "Claim", "source_refs": ["missing-ref"]}],
                "source_registry": [{"source_id": "known-ref"}],
            }],
            baseline=baseline,
            regression_threshold=0.05,
        )
        result = run_research_benchmark(request)
        self.assertEqual(result["regression_summary"]["status"], "regression_detected")
        self.assertEqual(result["regression_summary"]["threshold"], 0.05)
        self.assertTrue(result["regression_summary"]["items"])

    def test_benchmark_api_rejects_threshold_outside_range(self):
        from pydantic import ValidationError
        from app.main import ResearchBenchmarkRequest
        for threshold in (-0.01, 1.01):
            with self.subTest(threshold=threshold):
                with self.assertRaises(ValidationError):
                    ResearchBenchmarkRequest(
                        cases=[{"case_id": "fixture", "draft": "x", "claims": [], "source_registry": []}],
                        regression_threshold=threshold,
                    )

    def test_offline_benchmark_api_translates_invalid_case_to_400(self):
        from fastapi import HTTPException
        from app.main import ResearchBenchmarkRequest, run_research_benchmark
        request = ResearchBenchmarkRequest(cases=[{
            "case_id": "bad-fixture", "draft": "", "claims": [], "source_registry": [],
        }])
        with self.assertRaises(HTTPException) as raised:
            run_research_benchmark(request)
        self.assertEqual(raised.exception.status_code, 400)

    def test_staging_audit_export_returns_json_attachment(self):
        import json
        import os
        import tempfile
        from unittest.mock import patch
        from app.main import export_worker_staging_audit

        with tempfile.TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(temp, "audit.sqlite")}):
                response = export_worker_staging_audit("worker_001", limit=5)
        self.assertEqual(response.media_type, "application/json")
        self.assertIn("attachment; filename=", response.headers["content-disposition"])
        bundle = json.loads(response.body)
        self.assertEqual(bundle["export_type"], "offline_staging_audit_bundle")
        self.assertEqual(bundle["dashboard"]["experiment_count"], 0)
        self.assertTrue(bundle["limitations"])
        import hashlib
        integrity = bundle.pop("integrity")
        canonical = json.dumps(bundle, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        self.assertEqual(integrity["algorithm"], "sha256")
        self.assertEqual(
            integrity["canonical_bundle_sha256"],
            hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(integrity["authentication"], "not_provided")


    def test_staging_audit_export_rejects_unknown_worker(self):
        from fastapi import HTTPException
        from app.main import export_worker_staging_audit

        with self.assertRaises(HTTPException) as raised:
            export_worker_staging_audit("not-a-worker", limit=5)
        self.assertEqual(raised.exception.status_code, 400)


    def test_staging_audit_export_rejects_limits_outside_supported_range(self):
        from fastapi import HTTPException
        from app.main import export_worker_staging_audit

        for limit in (0, 201, True):
            with self.subTest(limit=limit):
                with self.assertRaises(HTTPException) as raised:
                    export_worker_staging_audit("worker_001", limit=limit)
                self.assertEqual(raised.exception.status_code, 400)
                self.assertEqual(raised.exception.detail, "limit must be between 1 and 200")


    def test_audit_integrity_verifier_detects_tampering(self):
        from app.audit_integrity import build_integrity_metadata, verify_integrity_metadata

        bundle = {"worker_id": "worker_1", "records": [{"count": 2}]}
        bundle["integrity"] = build_integrity_metadata(bundle)
        self.assertTrue(verify_integrity_metadata(bundle)["valid"])

        bundle["records"][0]["count"] = 3
        result = verify_integrity_metadata(bundle)
        self.assertFalse(result["valid"])
        self.assertEqual(result["reason"], "digest_mismatch")
        self.assertEqual(result["authentication"], "not_provided")

    def test_audit_integrity_verifier_reports_missing_metadata(self):
        from app.audit_integrity import verify_integrity_metadata

        self.assertEqual(
            verify_integrity_metadata({"data": "fixture"})["reason"],
            "integrity_metadata_missing",
        )

    def test_research_quality_dashboard_route_is_registered_once(self):
        # A duplicate GET registration makes the second handler unreachable at
        # runtime while still appearing in route inspection. Keep one contract.
        from app.main import app
        from route_utils import iter_routes
        path = "/api/workers/{worker_id}/research-quality-dashboard"
        matches = [
            route for route in iter_routes(app.routes)
            if getattr(route, "path", None) == path
            and "GET" in getattr(route, "methods", set())
        ]
        self.assertEqual(len(matches), 1)

        from fastapi.testclient import TestClient
        response = TestClient(app).get("/api/workers/worker_001/research-quality-dashboard")
        self.assertEqual(response.status_code, 200)


    def test_skill_use_review_endpoint_persists_bounded_evidence_and_review(self):
        import os
        import tempfile
        from unittest.mock import patch
        from app.main import SkillUseEvidenceReviewRequest, review_worker_task_skill_use, get_worker_skill_use_reviews
        task = {
            "task_id": "task-skill-review", "worker_id": "worker_018", "status": "completed",
            "result": {"skill_use_evidence": {
                "status": "deterministically_supported", "report_parse_status": "parsed_unverified",
                "validated_claim_count": 1, "rejected_claim_count": 0,
                "claims": [{"skill_id": "risk-management", "evidence": "do not persist this raw excerpt"}],
            }},
        }
        with tempfile.TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(temp, "review.sqlite")}), \
                 patch("app.main.get_research_task", return_value=task):
                request = SkillUseEvidenceReviewRequest(
                    decision="needs_revision", evidence_refs=["task:task-skill-review", "claim:0"],
                    rationale="Semantic review still required",
                )
                result = review_worker_task_skill_use("worker_018", "task-skill-review", request, None)
                stored = result["evidence_record"]["content"]
                self.assertEqual(stored["record_type"], "skill_use_evidence_record")
                self.assertEqual(stored["claim_skill_ids"], ["risk-management"])
                self.assertNotIn("do not persist this raw excerpt", str(stored))
                self.assertEqual(result["review"]["content"]["decision"], "needs_revision")
                second = review_worker_task_skill_use(
                    "worker_018", "task-skill-review",
                    SkillUseEvidenceReviewRequest(
                        decision="accepted", evidence_refs=["task:task-skill-review", "claim:0"],
                    ), None,
                )
                self.assertEqual(second["evidence_record"]["memory_id"], result["evidence_record"]["memory_id"])
                listing = get_worker_skill_use_reviews(
                    "worker_018", result["evidence_record"]["memory_id"], 50, None,
                )
                self.assertEqual(listing["count"], 2)
                self.assertEqual(listing["latest_decision"], "accepted")
                self.assertFalse(listing["reviews"][0]["reviewer_identity_authenticated"])

    def test_skill_use_review_endpoint_rejects_noncompleted_or_missing_task_evidence(self):
        from fastapi import HTTPException
        from unittest.mock import patch
        from app.main import SkillUseEvidenceReviewRequest, review_worker_task_skill_use
        request = SkillUseEvidenceReviewRequest(
            decision="accepted", evidence_refs=["task:task-pending"],
        )
        with patch("app.main.get_research_task", return_value=None):
            with self.assertRaises(HTTPException) as missing:
                review_worker_task_skill_use("worker_018", "task-pending", request, None)
            self.assertEqual(missing.exception.status_code, 404)
        with patch("app.main.get_research_task", return_value={
            "worker_id": "worker_018", "status": "queued", "result": {},
        }):
            with self.assertRaises(HTTPException) as pending:
                review_worker_task_skill_use("worker_018", "task-pending", request, None)
            self.assertEqual(pending.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
