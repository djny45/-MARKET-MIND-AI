import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.quant_research_sources import (
    ResearchSourceError,
    build_quant_research_plan,
    list_research_sources,
    resolve_research_sources,
    validate_research_artifact,
)


class _MonkeyPatch:
    """Minimal stdlib unittest replacement for pytest's monkeypatch fixture."""

    def __init__(self, test_case: unittest.TestCase):
        self._test_case = test_case

    def setattr(self, target, name_or_value, value=None):
        if isinstance(target, str):
            patcher = mock.patch(target, new=name_or_value)
        else:
            patcher = mock.patch.object(target, name_or_value, new=value)
        patcher.start()
        self._test_case.addCleanup(patcher.stop)


class QuantResearchSourcesTests(unittest.TestCase):
    def setUp(self):
        self._monkeypatch = _MonkeyPatch(self)

    def test_registry_exposes_exact_three_sources(self):
        sources = list_research_sources()
        assert {source["id"] for source in sources} == {
            "quantfinance_training", "orderbook_reference", "quant_developer_resources"
        }
        assert all(source["license_review_status"] == "unverified" for source in sources)


    def test_resolve_sources_is_reference_only(self):
        result = resolve_research_sources(["orderbook_reference"])
        assert result[0]["adapter_status"] == "resolved_reference_only"
        assert result[0]["content_digest"] is None
        assert "No upstream code" in result[0]["limitations"][2]


    def test_unknown_or_duplicate_source_rejected(self):
        with self.assertRaises(ResearchSourceError):
            resolve_research_sources(["some_random_repo"])
        with self.assertRaises(ResearchSourceError):
            resolve_research_sources(["orderbook_reference", "orderbook_reference"])


    def test_disabled_source_fails_closed(self):
        _td = tempfile.TemporaryDirectory()
        self.addCleanup(_td.cleanup)
        tmp_path = Path(_td.name)
        registry = {
            "schema_version": 1,
            "sources": [
                {"id": "quantfinance_training", "enabled": False},
                {"id": "orderbook_reference", "enabled": True},
                {"id": "quant_developer_resources", "enabled": True}
            ]
        }
        path = tmp_path / "registry.json"
        path.write_text(json.dumps(registry), encoding="utf-8")
        with self.assertRaisesRegex(ResearchSourceError, "disabled"):
            resolve_research_sources(["quantfinance_training"], path)


    def test_plan_contains_governance_and_three_specialist_stages(self):
        plan = build_quant_research_plan("Review quantitative research foundations.")
        assert plan["research_only"] is True
        assert plan["broker_execution"] is False
        assert plan["external_code_execution"] is False
        assert plan["require_human_review"] is True
        assert len([stage for stage in plan["stages"] if stage["kind"] == "specialist_research"]) == 3
        assert plan["stages"][-1]["status"] == "blocked_until_human_approval"


    def test_plan_rejects_invalid_brief_and_worker_count(self):
        with self.assertRaises(ResearchSourceError):
            build_quant_research_plan(" ")
        with self.assertRaises(ResearchSourceError):
            build_quant_research_plan("valid brief", max_specialists=4)


    def test_artifact_citations_must_be_registered(self):
        valid = validate_research_artifact(
            {"citations": [{"source_id": "orderbook_reference", "url": "https://github.com/Tzadiko/Orderbook"}]},
            ["orderbook_reference"],
        )
        assert valid["valid"] is True
        assert valid["verified_truth"] is False
        with self.assertRaises(ResearchSourceError):
            validate_research_artifact({"citations": [{"source_id": "unknown"}]}, ["orderbook_reference"])



    def test_dispatch_queues_one_existing_task_per_selected_source(self):
        monkeypatch = self._monkeypatch
        from app.analytical_agent_tasks import enqueue_research_task
        from app.quant_research_sources import enqueue_quant_research_plan

        calls = []

        def fake_enqueue(agent_id, brief, data):
            calls.append((agent_id, brief, data))
            return {
                "task_id": f"task-{len(calls)}",
                "status": "queued",
                "execution_mode": "persistent_sqlite_supervisor_queue",
            }

        monkeypatch.setattr("app.analytical_agent_tasks.enqueue_research_task", fake_enqueue)
        result = enqueue_quant_research_plan("Compare quant research foundations.")
        assert result["status"] == "queued"
        assert result["queued_count"] == 3
        assert result["source_content_fetched"] is False
        assert result["broker_execution"] is False
        assert len({item["worker_id"] for item in result["queued_tasks"]}) == 3
        assert {call[2]["research_source"]["id"] for call in calls} == {
            "quantfinance_training", "orderbook_reference", "quant_developer_resources"
        }
        assert all(call[2]["research_policy"]["external_code_execution"] is False for call in calls)


    def test_dispatch_reports_partial_queue_failure_without_claiming_atomicity(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import enqueue_quant_research_plan

        calls = []

        def fake_enqueue(agent_id, brief, data):
            calls.append(agent_id)
            if len(calls) == 2:
                raise RuntimeError("temporary queue failure")
            return {
                "task_id": "task-1",
                "status": "queued",
                "execution_mode": "persistent_sqlite_supervisor_queue",
            }

        monkeypatch.setattr("app.analytical_agent_tasks.enqueue_research_task", fake_enqueue)
        result = enqueue_quant_research_plan("Compare quant research foundations.")
        assert result["status"] == "partially_queued"
        assert result["queued_count"] == 1
        assert result["failed_source_id"] == "orderbook_reference"
        assert result["broker_execution"] is False


    def test_dispatch_rejects_unknown_sources_before_queueing(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import ResearchSourceError, enqueue_quant_research_plan

        def should_not_enqueue(*args, **kwargs):
            raise AssertionError("queue must not be called for invalid source IDs")

        monkeypatch.setattr("app.analytical_agent_tasks.enqueue_research_task", should_not_enqueue)
        with self.assertRaises(ResearchSourceError):
            enqueue_quant_research_plan("Brief", ["unregistered_source"])



    def test_dispatch_respects_specialist_cap(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import enqueue_quant_research_plan

        calls = []

        def fake_enqueue(agent_id, brief, data):
            calls.append(data["research_source"]["id"])
            return {
                "task_id": f"task-{len(calls)}",
                "status": "queued",
                "execution_mode": "persistent_sqlite_supervisor_queue",
            }

        monkeypatch.setattr("app.analytical_agent_tasks.enqueue_research_task", fake_enqueue)
        result = enqueue_quant_research_plan(
            "Review quant methods and microstructure.",
            max_specialists=1,
        )
        assert result["queued_count"] == 1
        assert result["requested_source_count"] == 1
        assert len(result["omitted_source_ids"]) == 2
        assert len(calls) == 1



    def test_dispatch_rejects_brief_that_would_overflow_existing_task_contract(self):
        from app.quant_research_sources import ResearchSourceError, enqueue_quant_research_plan

        with self.assertRaisesRegex(ResearchSourceError, "3400"):
            enqueue_quant_research_plan("x" * 3401)


    def test_result_without_source_text_is_blocked_and_not_persisted(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import validate_and_record_quant_research_result

        def must_not_store(*args, **kwargs):
            raise AssertionError("unverified result must not enter worker memory")

        monkeypatch.setattr("app.worker_memory.append_memory", must_not_store)
        result = validate_and_record_quant_research_result(
            workflow_id="quant-research:abc123",
            worker_id="worker_001",
            artifact={
                "draft": "A research finding.",
                "claims": [{
                    "text": "A research finding",
                    "citations": [{"source_id": "orderbook_reference", "excerpt": "some quote"}],
                }],
            },
            source_registry=[{"source_id": "orderbook_reference", "title": "Orderbook reference"}],
        )
        assert result["status"] == "blocked_needs_evidence_review"
        assert result["persisted"] is False
        assert result["citation_audit"]["claims"][0]["citations"][0]["status"] == "source_text_unavailable"


    def test_exact_source_excerpt_creates_candidate_pending_human_review(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import validate_and_record_quant_research_result

        stored = {}

        def fake_append(worker_id, memory_type, content, source_refs, quality_status):
            stored.update({
                "worker_id": worker_id, "memory_type": memory_type, "content": content,
                "source_refs": source_refs, "quality_status": quality_status,
            })
            return {"memory_id": "candidate-123", "source_refs": source_refs}

        monkeypatch.setattr("app.worker_memory.append_memory", fake_append)
        source_text = "Order book depth can affect displayed liquidity."
        result = validate_and_record_quant_research_result(
            workflow_id="quant-research:abc123",
            worker_id="worker_001",
            artifact={
                "draft": "Order book depth can affect displayed liquidity.",
                "claims": [{
                    "text": "Order book depth can affect displayed liquidity.",
                    "citations": [{
                        "source_id": "orderbook_reference",
                        "excerpt": "Order book depth can affect displayed liquidity.",
                    }],
                }],
            },
            source_registry=[{
                "source_id": "orderbook_reference",
                "title": "Orderbook reference",
                "text": source_text,
                "url": "https://example.invalid/orderbook",
            }],
        )
        assert result["status"] == "candidate_pending_human_review"
        assert result["persisted"] is True
        assert result["candidate_memory_id"] == "candidate-123"
        assert stored["worker_id"] == "worker_001"
        assert stored["memory_type"] == "validation_result"
        assert stored["content"]["review_required"] is True
        assert stored["quality_status"] == "partial"
        assert result["model_training_or_strategy_activation"] is False


    def test_result_rejects_unregistered_citation_before_memory_write(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import ResearchSourceError, validate_and_record_quant_research_result

        def must_not_store(*args, **kwargs):
            raise AssertionError("unregistered result must not enter worker memory")

        monkeypatch.setattr("app.worker_memory.append_memory", must_not_store)
        with self.assertRaisesRegex(ResearchSourceError, "outside"):
            validate_and_record_quant_research_result(
                workflow_id="quant-research:abc123",
                worker_id="worker_001",
                artifact={
                    "draft": "Claim.",
                    "claims": [{
                        "text": "Claim",
                        "citations": [{"source_id": "unregistered", "excerpt": "Claim"}],
                    }],
                },
                source_registry=[{"source_id": "orderbook_reference", "text": "Claim"}],
            )


    def test_pinned_source_intake_requires_license_evidence_before_content(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import prepare_pinned_quant_source_candidate

        calls = []
        def license_fetch(**kwargs):
            calls.append("license")
            return {
                "repository_url": kwargs["repository_url"],
                "commit_sha": kwargs["commit_sha"],
                "license_file_found": True,
                "license_file_sha256": "a" * 64,
                "license_text": "MIT License",
                "license_evidence_status": "license_file_found_pending_human_review",
            }
        def content_fetch(**kwargs):
            calls.append("content")
            return {
                "candidate_id": "candidate-1",
                "repository_url": kwargs["repository_url"],
                "commit_sha": kwargs["commit_sha"],
                "file_path": kwargs["file_path"],
                "license_spdx": kwargs["license_spdx"],
                "content": "bounded documentation",
                "content_sha256": "b" * 64,
            }
        def review(candidate, evidence):
            calls.append("review")
            return {"evidence_match": True, "review_status": "pending_human_review", "reuse_approved": False}

        monkeypatch.setattr("app.github_license_evidence.fetch_pinned_license_evidence", license_fetch)
        monkeypatch.setattr("app.github_pinned_extraction.fetch_pinned_text_candidate", content_fetch)
        monkeypatch.setattr("app.open_source_license_review.build_license_review_checklist", review)

        result = prepare_pinned_quant_source_candidate(
            source_id="orderbook_reference",
            commit_sha="a" * 40,
            file_path="README.md",
            license_spdx="MIT",
        )
        assert calls == ["license", "content", "review"]
        assert result["status"] == "candidate_pending_human_review"
        assert result["reuse_approved"] is False
        assert result["execution_allowed"] is False
        assert result["content_digest"] == "b" * 64


    def test_pinned_source_intake_blocks_content_when_license_file_missing(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import prepare_pinned_quant_source_candidate

        def license_fetch(**kwargs):
            return {
                "repository_url": kwargs["repository_url"],
                "commit_sha": kwargs["commit_sha"],
                "license_file_found": False,
                "license_evidence_status": "not_found_at_pinned_root",
            }
        def content_fetch(**kwargs):
            raise AssertionError("content must not be fetched without license evidence")

        monkeypatch.setattr("app.github_license_evidence.fetch_pinned_license_evidence", license_fetch)
        monkeypatch.setattr("app.github_pinned_extraction.fetch_pinned_text_candidate", content_fetch)
        result = prepare_pinned_quant_source_candidate(
            source_id="orderbook_reference",
            commit_sha="a" * 40,
            file_path="README.md",
            license_spdx="MIT",
        )
        assert result["status"] == "blocked_license_evidence_missing"
        assert result["content_fetched"] is False
        assert result["reuse_approved"] is False


    def test_pinned_source_intake_rejects_unregistered_source_before_fetch(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import ResearchSourceError, prepare_pinned_quant_source_candidate

        def must_not_fetch(**kwargs):
            raise AssertionError("unregistered repository must not be contacted")

        monkeypatch.setattr("app.github_license_evidence.fetch_pinned_license_evidence", must_not_fetch)
        with self.assertRaisesRegex(ResearchSourceError, "allowlist"):
            prepare_pinned_quant_source_candidate(
                source_id="external_unknown",
                commit_sha="a" * 40,
                file_path="README.md",
                license_spdx="MIT",
            )


    def test_pinned_source_intake_rejects_non_hex_commit_before_fetch(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import ResearchSourceError, prepare_pinned_quant_source_candidate

        def must_not_fetch(**kwargs):
            raise AssertionError("invalid commit SHA must be rejected before network access")

        monkeypatch.setattr("app.github_license_evidence.fetch_pinned_license_evidence", must_not_fetch)
        with self.assertRaisesRegex(ResearchSourceError, "hexadecimal"):
            prepare_pinned_quant_source_candidate(
                source_id="orderbook_reference",
                commit_sha="z" * 40,
                file_path="README.md",
                license_spdx="MIT",
            )


    def test_pinned_source_intake_rejects_unsafe_or_non_documentation_paths_before_fetch(self):
        monkeypatch = self._monkeypatch
        for file_path in [
        "../README.md",
        "/README.md",
        "docs\\\\README.md",
        "src/strategy.py",
        "not-a-doc",
    ]:
            with self.subTest(file_path=file_path):
                from app.quant_research_sources import ResearchSourceError, prepare_pinned_quant_source_candidate

                def must_not_fetch(**kwargs):
                    raise AssertionError("invalid documentation path must be rejected before network access")

                monkeypatch.setattr("app.github_license_evidence.fetch_pinned_license_evidence", must_not_fetch)
                with self.assertRaises(ResearchSourceError):
                    prepare_pinned_quant_source_candidate(
                        source_id="orderbook_reference",
                        commit_sha="a" * 40,
                        file_path=file_path,
                        license_spdx="MIT",
                    )


    def test_pinned_source_intake_rejects_disallowed_spdx_before_fetch(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import ResearchSourceError, prepare_pinned_quant_source_candidate

        def must_not_fetch(**kwargs):
            raise AssertionError("disallowed SPDX assertion must be rejected before network access")

        monkeypatch.setattr("app.github_license_evidence.fetch_pinned_license_evidence", must_not_fetch)
        with self.assertRaisesRegex(ResearchSourceError, "allowed SPDX"):
            prepare_pinned_quant_source_candidate(
                source_id="orderbook_reference",
                commit_sha="a" * 40,
                file_path="README.md",
                license_spdx="GPL-3.0",
            )


    def test_pinned_source_intake_blocks_mismatched_license_evidence(self):
        monkeypatch = self._monkeypatch
        from app.quant_research_sources import ResearchSourceError, prepare_pinned_quant_source_candidate

        monkeypatch.setattr("app.github_license_evidence.fetch_pinned_license_evidence", lambda **kwargs: {
            "repository_url": "https://github.com/unrelated/repo",
            "commit_sha": "b" * 40,
            "license_file_found": True,
            "license_file_sha256": "a" * 64,
            "license_text": "MIT License",
            "license_evidence_status": "license_file_found_pending_human_review",
        })
        monkeypatch.setattr("app.github_pinned_extraction.fetch_pinned_text_candidate", lambda **kwargs: {
            "candidate_id": "candidate-1",
            "repository_url": kwargs["repository_url"],
            "commit_sha": kwargs["commit_sha"],
            "file_path": kwargs["file_path"],
            "license_spdx": kwargs["license_spdx"],
            "content": "bounded documentation",
            "content_sha256": "b" * 64,
        })
        monkeypatch.setattr("app.open_source_license_review.build_license_review_checklist", lambda *args: {
            "evidence_match": False,
            "review_status": "pending_human_review",
        })
        with self.assertRaisesRegex(ResearchSourceError, "did not match"):
            prepare_pinned_quant_source_candidate(
                source_id="orderbook_reference",
                commit_sha="a" * 40,
                file_path="README.md",
                license_spdx="MIT",
            )


    def test_pinned_license_evidence_recognizes_case_insensitive_license_extensions(self):
        monkeypatch = self._monkeypatch
        import base64
        from app import github_license_evidence

        license_text = "MIT License\\nPermission is hereby granted."
        encoded = base64.b64encode(license_text.encode("utf-8")).decode("ascii")
        responses = iter([
            {"sha": "a" * 40},
            [{"type": "file", "name": "LICENSE.md", "size": len(license_text.encode("utf-8"))}],
            {"type": "file", "encoding": "base64", "content": encoded},
        ])
        monkeypatch.setattr(github_license_evidence, "_get_json", lambda url: next(responses))

        evidence = github_license_evidence.fetch_pinned_license_evidence(
            repository_url="https://github.com/example/project",
            commit_sha="a" * 40,
        )
        assert evidence["license_file_found"] is True
        assert evidence["license_file_path"] == "LICENSE.md"
        assert evidence["license_text"] == license_text


    def test_candidate_review_uses_authenticated_operator_identity(self):
        monkeypatch = self._monkeypatch
        from app import main
        from app.main import WorkerMemoryCandidateReviewRequest

        captured = {}
        monkeypatch.setattr(main.user_auth, "enabled", lambda: True)

        def fake_review(worker_id, memory_id, decision, reviewer, rationale):
            captured.update({
                "worker_id": worker_id,
                "memory_id": memory_id,
                "decision": decision,
                "reviewer": reviewer,
                "rationale": rationale,
            })
            return {"status": "recorded"}

        monkeypatch.setattr(main, "review_learning_candidate", fake_review)
        request = WorkerMemoryCandidateReviewRequest(
            decision="approved",
            reviewer="spoofed-request-body-name",
            rationale="Evidence reviewed.",
        )

        result = main.review_worker_learning_candidate(
            "worker_001",
            "memory_123",
            request,
            authorization={"username": "verified.operator", "role": "operator"},
        )

        assert result == {"status": "recorded"}
        assert captured["reviewer"] == "verified.operator"


    def test_candidate_review_marks_local_development_identity_unverified(self):
        monkeypatch = self._monkeypatch
        from app import main
        from app.main import WorkerMemoryCandidateReviewRequest

        captured = {}
        monkeypatch.setattr(main.user_auth, "enabled", lambda: False)
        monkeypatch.setattr(
            main,
            "review_learning_candidate",
            lambda worker_id, memory_id, decision, reviewer, rationale: captured.update(
                reviewer=reviewer
            ) or {"status": "recorded"},
        )
        request = WorkerMemoryCandidateReviewRequest(
            decision="approved",
            reviewer="spoofed-request-body-name",
            rationale="Local test.",
        )

        result = main.review_worker_learning_candidate(
            "worker_001", "memory_123", request, authorization=None
        )

        assert result == {"status": "recorded"}
        assert captured["reviewer"] == "local-development-unverified"


    def test_improvement_proposal_review_uses_authenticated_operator_identity(self):
        monkeypatch = self._monkeypatch
        from app import main
        from app.main import ImprovementProposalReviewRequest

        captured = {}
        monkeypatch.setattr(main.user_auth, "enabled", lambda: True)
        monkeypatch.setattr(
            main,
            "review_improvement_proposal",
            lambda worker_id, proposal_id, decision, reviewer, rationale: captured.update(
                reviewer=reviewer
            ) or {"status": "recorded"},
        )
        request = ImprovementProposalReviewRequest(
            decision="approved_for_staging",
            reviewer="spoofed-request-body-name",
            rationale="Reviewed.",
        )

        result = main.review_worker_improvement_proposal(
            "worker_001",
            "proposal_123",
            request,
            authorization={"username": "verified.operator", "role": "operator"},
        )

        assert result == {"status": "recorded"}
        assert captured["reviewer"] == "verified.operator"


    def test_improvement_proposal_review_marks_local_development_unverified(self):
        monkeypatch = self._monkeypatch
        from app import main
        from app.main import ImprovementProposalReviewRequest

        captured = {}
        monkeypatch.setattr(main.user_auth, "enabled", lambda: False)
        monkeypatch.setattr(
            main,
            "review_improvement_proposal",
            lambda worker_id, proposal_id, decision, reviewer, rationale: captured.update(
                reviewer=reviewer
            ) or {"status": "recorded"},
        )
        request = ImprovementProposalReviewRequest(
            decision="approved_for_staging",
            reviewer="spoofed-request-body-name",
            rationale="Local test.",
        )

        result = main.review_worker_improvement_proposal(
            "worker_001", "proposal_123", request, authorization=None
        )

        assert result == {"status": "recorded"}
        assert captured["reviewer"] == "local-development-unverified"


    def test_synthesis_review_uses_authenticated_operator_identity(self):
        monkeypatch = self._monkeypatch
        from app import main
        from app.main import SynthesisReviewRequest

        captured = {}
        monkeypatch.setattr(main.user_auth, "enabled", lambda: True)
        monkeypatch.setattr(
            main, "build_synthesis_review",
            lambda **kwargs: captured.update(kwargs) or {"status": "reviewed"},
        )
        monkeypatch.setattr(
            main.workspace, "save_synthesis_review",
            lambda review: {"saved": review},
        )
        request = SynthesisReviewRequest(
            draft="A short research draft.",
            claims=[],
            source_registry=[],
            decision="reject",
            reviewer="spoofed-request-body-name",
            review_note="Insufficient evidence.",
        )

        result = main.review_research_synthesis(
            request,
            authorization={"username": "verified.operator", "role": "operator"},
        )

        assert result["saved"]["status"] == "reviewed"
        assert captured["reviewer"] == "verified.operator"


    def test_synthesis_review_marks_local_development_identity_unverified(self):
        monkeypatch = self._monkeypatch
        from app import main
        from app.main import SynthesisReviewRequest

        captured = {}
        monkeypatch.setattr(main.user_auth, "enabled", lambda: False)
        monkeypatch.setattr(
            main, "build_synthesis_review",
            lambda **kwargs: captured.update(kwargs) or {"status": "reviewed"},
        )
        monkeypatch.setattr(
            main.workspace, "save_synthesis_review",
            lambda review: {"saved": review},
        )
        request = SynthesisReviewRequest(
            draft="A short research draft.",
            claims=[],
            source_registry=[],
            decision="reject",
            reviewer="spoofed-request-body-name",
            review_note="Insufficient evidence.",
        )

        result = main.review_research_synthesis(request, authorization=None)

        assert result["saved"]["status"] == "reviewed"
        assert captured["reviewer"] == "local-development-unverified"


    def test_analytical_agent_proposal_review_uses_authenticated_operator_identity(self):
        monkeypatch = self._monkeypatch
        from app import main
        from app.main import AgentProposalReviewRequest

        captured = {}
        monkeypatch.setattr(main.user_auth, "enabled", lambda: True)
        monkeypatch.setattr(
            main, "read_memory",
            lambda worker_id, memory_type, limit: {
                "memory": [{
                    "memory_id": "proposal_123",
                    "created_at": "2026-12-19T00:00:00Z",
                    "content": {"update_proposal": {"title": "Test proposal"}},
                }]
            },
        )
        monkeypatch.setattr(
            main, "append_memory",
            lambda worker_id, memory_type, content, source_refs, quality_status: (
                captured.update(content=content) or {"memory_id": "review_456"}
            ),
        )
        request = AgentProposalReviewRequest(
            reviewer="spoofed-request-body-name",
            decision="reject",
            review_note="Evidence is insufficient.",
            tests_checked=False,
            rollback_plan="No change was applied.",
        )

        result = main.analytical_agent_review_update_proposal(
            "worker_001", "proposal_123", request,
            authorization={"username": "verified.operator", "role": "operator"},
        )

        assert result["review"]["reviewer"] == "verified.operator"
        assert captured["content"]["proposal_review"]["reviewer"] == "verified.operator"
        assert result["applied"] is False


    def test_analytical_agent_proposal_review_marks_local_development_unverified(self):
        monkeypatch = self._monkeypatch
        from app import main
        from app.main import AgentProposalReviewRequest

        monkeypatch.setattr(main.user_auth, "enabled", lambda: False)
        monkeypatch.setattr(
            main, "read_memory",
            lambda worker_id, memory_type, limit: {
                "memory": [{
                    "memory_id": "proposal_123",
                    "created_at": "2026-12-19T00:00:00Z",
                    "content": {"update_proposal": {"title": "Test proposal"}},
                }]
            },
        )
        monkeypatch.setattr(
            main, "append_memory",
            lambda worker_id, memory_type, content, source_refs, quality_status: {
                "memory_id": "review_456"
            },
        )
        request = AgentProposalReviewRequest(
            reviewer="spoofed-request-body-name",
            decision="reject",
            review_note="Local test.",
            tests_checked=False,
            rollback_plan="No change was applied.",
        )

        result = main.analytical_agent_review_update_proposal(
            "worker_001", "proposal_123", request, authorization=None
        )

        assert result["review"]["reviewer"] == "local-development-unverified"
        assert result["applied"] is False


if __name__ == "__main__":
    unittest.main()
