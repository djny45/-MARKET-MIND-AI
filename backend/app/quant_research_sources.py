"""Governed adapters for external quantitative-research references.

This module intentionally resolves source metadata only. It never downloads,
imports, executes, or redistributes upstream code or notebooks.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .workers import list_workers

_REGISTRY_PATH = Path(__file__).resolve().parents[2] / "config" / "research_sources" / "quant_sources.json"
_ALLOWED_IDS = {
    "quantfinance_training",
    "orderbook_reference",
    "quant_developer_resources",
}


class ResearchSourceError(ValueError):
    """Raised when a research source request violates registry policy."""


def load_source_registry(path: str | Path | None = None) -> dict[str, Any]:
    registry_path = Path(path) if path else _REGISTRY_PATH
    try:
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ResearchSourceError("Research source registry is unavailable or invalid.") from exc
    if registry.get("schema_version") != 1 or not isinstance(registry.get("sources"), list):
        raise ResearchSourceError("Unsupported research source registry schema.")
    ids = [item.get("id") for item in registry["sources"] if isinstance(item, dict)]
    if len(ids) != len(registry["sources"]) or len(ids) != len(set(ids)):
        raise ResearchSourceError("Research source IDs must be unique objects.")
    if set(ids) != _ALLOWED_IDS:
        raise ResearchSourceError("Registry must contain exactly the approved source IDs.")
    return registry


def list_research_sources(path: str | Path | None = None) -> list[dict[str, Any]]:
    registry = load_source_registry(path)
    return [
        {
            "id": source["id"],
            "name": source["name"],
            "repository": source["repository"],
            "role": source["role"],
            "topics": list(source.get("topics", [])),
            "license_review_status": source.get("license_review_status", "unverified"),
            "enabled": bool(source.get("enabled", False)),
            "content_policy": source.get("content_policy", "link_only"),
        }
        for source in registry["sources"]
    ]


def resolve_research_sources(source_ids: list[str] | None = None, path: str | Path | None = None) -> list[dict[str, Any]]:
    """Resolve allowlisted sources to reference-only adapter envelopes."""
    registry = load_source_registry(path)
    requested = source_ids if source_ids is not None else [item["id"] for item in registry["sources"]]
    if not isinstance(requested, list) or not requested:
        raise ResearchSourceError("At least one source ID is required.")
    if len(requested) != len(set(requested)):
        raise ResearchSourceError("Duplicate source IDs are not allowed.")
    unknown = set(requested) - _ALLOWED_IDS
    if unknown:
        raise ResearchSourceError(f"Unapproved source IDs: {', '.join(sorted(unknown))}")
    by_id = {item["id"]: item for item in registry["sources"]}
    resolved = []
    for source_id in requested:
        source = by_id[source_id]
        if not source.get("enabled", False):
            raise ResearchSourceError(f"Research source is disabled: {source_id}")
        resolved.append({
            "id": source_id,
            "source_id": source_id,
            "source_name": source["name"],
            "role": source["role"],
            "source_url": source["repository"],
            "upstream_ref": source.get("default_branch"),
            "content_kind": "repository_reference",
            "license_review_status": source.get("license_review_status", "unverified"),
            "attribution": source["repository"],
            "content_digest": None,
            "retrieved_at": None,
            "limitations": [
                "Reference metadata only; upstream content has not been fetched.",
                "License and file-level reuse terms must be reviewed before copying.",
                "No upstream code or notebook execution is permitted by this adapter.",
            ],
            "adapter_status": "resolved_reference_only",
        })
    return resolved


def build_quant_research_plan(
    brief: str,
    source_ids: list[str] | None = None,
    *,
    max_specialists: int = 3,
    path: str | Path | None = None,
) -> dict[str, Any]:
    """Build a deterministic research DAG descriptor; does not execute tasks."""
    if not isinstance(brief, str) or not brief.strip() or len(brief) > 4000:
        raise ResearchSourceError("brief must contain 1–4000 characters.")
    if isinstance(max_specialists, bool) or not isinstance(max_specialists, int) or not 1 <= max_specialists <= 3:
        raise ResearchSourceError("max_specialists must be between 1 and 3.")
    sources = resolve_research_sources(source_ids, path)
    brief_digest = hashlib.sha256(brief.strip().encode("utf-8")).hexdigest()
    source_digest = hashlib.sha256(
        json.dumps([item["source_id"] for item in sources], separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {
        "workflow_id": f"quant-research:{brief_digest[:16]}",
        "title": "External quant research orchestration",
        "brief": brief.strip(),
        "source_ids": [item["source_id"] for item in sources],
        "sources": sources,
        "execution_mode": "reference_only",
        "research_only": True,
        "broker_execution": False,
        "external_code_execution": False,
        "require_human_review": True,
        "provenance": {
            "source_registry_digest": source_digest,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "claim_policy": "Every source-derived claim must cite a registered source ID.",
        },
        "stages": [
            {"id": "resolve_sources", "kind": "registry_resolution", "status": "planned"},
            {"id": "license_gate", "kind": "license_and_attribution_review", "status": "required_before_excerpts"},
            {"id": "quant_methods", "kind": "specialist_research", "specialty": "quantitative_methods", "source_ids": ["quantfinance_training"], "status": "planned"},
            {"id": "microstructure", "kind": "specialist_research", "specialty": "market_microstructure", "source_ids": ["orderbook_reference"], "status": "planned"},
            {"id": "engineering", "kind": "specialist_research", "specialty": "quant_engineering", "source_ids": ["quant_developer_resources"], "status": "planned"},
            {"id": "provenance_validation", "kind": "evidence_validation", "status": "required"},
            {"id": "synthesis", "kind": "shared_intelligence_synthesis", "max_specialists": max_specialists, "status": "planned"},
            {"id": "human_review", "kind": "human_approval", "status": "required"},
            {"id": "persist", "kind": "reviewed_research_artifact", "status": "blocked_until_human_approval"},
        ],
    }


def validate_research_artifact(artifact: dict[str, Any], source_ids: list[str]) -> dict[str, Any]:
    """Validate citation IDs and prevent unregistered source attribution."""
    if not isinstance(artifact, dict):
        raise ResearchSourceError("Research artifact must be an object.")
    allowed = set(source_ids)
    citations = artifact.get("citations", [])
    if not isinstance(citations, list):
        raise ResearchSourceError("citations must be a list.")
    invalid = []
    for item in citations:
        if not isinstance(item, dict) or item.get("source_id") not in allowed:
            invalid.append(item.get("source_id") if isinstance(item, dict) else None)
    if invalid:
        raise ResearchSourceError("Artifact contains missing or unregistered source IDs.")
    return {
        "valid": True,
        "citation_count": len(citations),
        "source_ids": sorted({item["source_id"] for item in citations}),
        "human_review_required": True,
        "verified_truth": False,
    }


def enqueue_quant_research_plan(
    brief: str,
    source_ids: list[str] | None = None,
    *,
    max_specialists: int = 3,
    path: str | Path | None = None,
) -> dict[str, Any]:
    """Create auditable queued specialist tasks using the existing SQLite task queue.

    Tasks receive registered source metadata only. They do not fetch repository
    contents; the supervisor executes them through the existing shared core.
    """
    from .analytical_agent_tasks import enqueue_research_task

    if not isinstance(brief, str) or not brief.strip() or len(brief.strip()) > 3400:
        raise ResearchSourceError("dispatch brief must contain 1–3400 characters so the bounded task instructions fit.")
    plan = build_quant_research_plan(
        brief, source_ids, max_specialists=max_specialists, path=path
    )
    department_by_source = {
        "quantfinance_training": "quantitative_research",
        "orderbook_reference": "volume_liquidity",
        "quant_developer_resources": "quantitative_research",
    }
    workers = list_workers()
    used_worker_ids: set[str] = set()
    queued = []
    selected_sources = plan["sources"][:max_specialists]
    for source in selected_sources:
        department = department_by_source[source["source_id"]]
        candidate = next(
            (
                worker for worker in workers
                if worker["department"] == department
                and worker["id"] not in used_worker_ids
            ),
            None,
        )
        if candidate is None:
            raise ResearchSourceError(
                f"No unused registered specialist is available for {source['source_id']}."
            )
        used_worker_ids.add(candidate["id"])
        task_brief = (
            f"{brief.strip()}\n\n"
            f"Research assignment: {source['role']}. "
            "Use only the source metadata supplied below. Do not claim to have "
            "read repository files, fetched live information, or verified the license. "
            "Return a research outline, known limitations, and questions requiring "
            "a later source-content review. Do not execute code or recommend trades."
        )
        task_data = {
            "research_workflow_id": plan["workflow_id"],
            "research_source": source,
            "research_policy": {
                "mode": "reference_metadata_only",
                "external_fetch_performed": False,
                "external_code_execution": False,
                "license_review_status": source["license_review_status"],
                "human_review_required": True,
                "broker_execution": False,
            },
        }
        try:
            task = enqueue_research_task(candidate["id"], task_brief, task_data)
        except Exception as exc:
            # Preserve already queued task IDs for safe reconciliation; never
            # pretend the batch was atomic across independent SQLite inserts.
            return {
                "workflow_id": plan["workflow_id"],
                "status": "partially_queued" if queued else "queue_failed",
                "queued_count": len(queued),
                "requested_source_count": len(selected_sources),
                "omitted_source_ids": [item["source_id"] for item in plan["sources"][len(selected_sources):]],
                "queued_tasks": queued,
                "failed_source_id": source["source_id"],
                "error_type": type(exc).__name__,
                "research_only": True,
                "broker_execution": False,
            }
        queued.append({
            "source_id": source["source_id"],
            "worker_id": candidate["id"],
            "department": candidate["department"],
            "task_id": task["task_id"],
            "status": task["status"],
            "execution_mode": task["execution_mode"],
        })
    return {
        "workflow_id": plan["workflow_id"],
        "status": "queued",
        "queued_count": len(queued),
        "requested_source_count": len(selected_sources),
        "omitted_source_ids": [item["source_id"] for item in plan["sources"][len(selected_sources):]],
        "queued_tasks": queued,
        "execution_mode": "existing_sqlite_supervisor_queue",
        "source_content_fetched": False,
        "research_only": True,
        "broker_execution": False,
        "human_review_required": True,
        "note": "Tasks are queued, not yet executed. They contain source metadata only; repository content retrieval and license verification remain separate gated work.",
    }


def validate_and_record_quant_research_result(
    *,
    workflow_id: str,
    artifact: dict[str, Any],
    source_registry: list[dict[str, Any]],
    worker_id: str,
) -> dict[str, Any]:
    """Audit a completed specialist artifact and store only evidence-traceable candidates.

    Source text must be supplied by a separately governed retrieval step. Registry
    membership or citation URLs alone are insufficient for candidate persistence.
    """
    from .research_citation_audit import audit_claim_citations
    from .research_evidence_audit import audit_evidence
    from .research_quality_eval import evaluate_research_draft
    from .worker_memory import append_memory

    if not isinstance(workflow_id, str) or not workflow_id.startswith("quant-research:") or len(workflow_id) > 100:
        raise ResearchSourceError("workflow_id must identify a quant-research workflow.")
    if not isinstance(artifact, dict):
        raise ResearchSourceError("artifact must be an object.")
    if not isinstance(source_registry, list) or not source_registry:
        raise ResearchSourceError("source_registry must include supplied source records.")
    claims = artifact.get("claims")
    draft = artifact.get("draft")
    if not isinstance(claims, list) or not isinstance(draft, str):
        raise ResearchSourceError("artifact requires draft text and a claims list.")
    try:
        citation_audit = audit_claim_citations(claims=claims, source_registry=source_registry)
        claim_refs = [
            {"text": claim["text"], "source_refs": sorted({
                citation.get("source_id") for citation in claim.get("citations", [])
                if isinstance(citation, dict) and isinstance(citation.get("source_id"), str)
            })}
            for claim in claims
        ]
        quality = evaluate_research_draft(
            draft=draft, claims=claim_refs, source_registry=source_registry
        )
        evidence = audit_evidence(claims=claim_refs, source_registry=source_registry)
    except (TypeError, ValueError, KeyError) as exc:
        raise ResearchSourceError(f"Research result failed structural validation: {exc}") from exc

    source_ids = {source.get("source_id") for source in source_registry if isinstance(source, dict)}
    citation_ids = {
        citation.get("source_id")
        for claim in claims if isinstance(claim, dict)
        for citation in claim.get("citations", []) if isinstance(citation, dict)
    }
    if not citation_ids or not citation_ids.issubset(source_ids):
        raise ResearchSourceError("Research result contains no citations or references outside its supplied source registry.")

    metrics = quality.get("metrics", {})
    fully_traceable = (
        citation_audit.get("status") == "passed"
        and all(report.get("citation_status") == "all_citations_matched_source_text"
                for report in citation_audit.get("claims", []))
        and bool(claims)
        and metrics.get("claim_reference_coverage") == 1.0
        and metrics.get("known_source_reference_coverage") == 1.0
        and metrics.get("unknown_source_id_count") == 0
    )
    if not fully_traceable:
        return {
            "status": "blocked_needs_evidence_review",
            "persisted": False,
            "workflow_id": workflow_id,
            "citation_audit": citation_audit,
            "quality_evaluation": quality,
            "evidence_audit": evidence,
            "human_review_required": True,
            "note": "No memory candidate was created. Supply source text and exact excerpts through an approved retrieval step; citation IDs alone are not evidence.",
        }

    source_refs = sorted(citation_ids)
    content = {
        "record_type": "research_quality_learning_candidate",
        "candidate_kind": "quant_research_result",
        "workflow_id": workflow_id,
        "draft": draft,
        "claims": claims,
        "audits": {
            "citation_audit": citation_audit,
            "quality_evaluation": quality,
            "evidence_audit": evidence,
        },
        "review_required": True,
        "promotion_boundary": "human_review_required_no_model_training_no_strategy_activation",
    }
    try:
        saved = append_memory(
            worker_id, "validation_result", content,
            [f"quant_source:{source_id}" for source_id in source_refs],
            quality_status="partial",
        )
    except ValueError as exc:
        raise ResearchSourceError(f"Research candidate could not be stored: {exc}") from exc
    return {
        "status": "candidate_pending_human_review",
        "persisted": True,
        "workflow_id": workflow_id,
        "candidate_memory_id": saved["memory_id"],
        "worker_id": worker_id,
        "source_refs": saved["source_refs"],
        "citation_audit": citation_audit,
        "quality_evaluation": quality,
        "evidence_audit": evidence,
        "human_review_required": True,
        "model_training_or_strategy_activation": False,
    }


def prepare_pinned_quant_source_candidate(
    *,
    source_id: str,
    commit_sha: str,
    file_path: str,
    license_spdx: str,
    path: str | Path | None = None,
) -> dict[str, Any]:
    """Retrieve one allowlisted, commit-pinned text file for human license review.

    The caller-supplied SPDX value is an assertion, not verified evidence. A
    matching pinned root license file must be retrieved before the text file.
    The resulting candidate is never auto-approved, copied into runtime code,
    or executed.
    """
    from .github_license_evidence import fetch_pinned_license_evidence
    from .github_pinned_extraction import fetch_pinned_text_candidate
    from .open_source_license_review import build_license_review_checklist

    if not isinstance(source_id, str) or source_id not in _ALLOWED_IDS:
        raise ResearchSourceError("Source ID is not in the quant research allowlist.")
    if not isinstance(commit_sha, str) or re.fullmatch(r"[0-9a-fA-F]{40}", commit_sha) is None:
        raise ResearchSourceError("A full hexadecimal 40-character pinned commit SHA is required.")
    if not isinstance(file_path, str) or not file_path.strip() or len(file_path) > 500:
        raise ResearchSourceError("file_path must be a non-empty repository-relative documentation path.")
    if not isinstance(license_spdx, str) or license_spdx.strip() not in {
        "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MIT", "MPL-2.0"
    }:
        raise ResearchSourceError("license_spdx must be an allowed SPDX assertion before source retrieval.")
    normalized_path = file_path.strip()
    if (normalized_path.startswith("/") or "\\" in normalized_path
            or any(part in {"", ".", ".."} for part in normalized_path.split("/"))):
        raise ResearchSourceError("file_path must be a safe repository-relative path.")
    if not normalized_path.lower().endswith((".md", ".markdown", ".rst", ".txt", ".adoc")):
        raise ResearchSourceError("Only documentation text files (.md, .markdown, .rst, .txt, .adoc) are eligible for this intake.")

    registry = load_source_registry(path)
    source = next(item for item in registry["sources"] if item["id"] == source_id)
    if not source.get("enabled", False):
        raise ResearchSourceError(f"Research source is disabled: {source_id}")
    repository_url = source.get("repository")
    if not isinstance(repository_url, str):
        raise ResearchSourceError("Registered source repository URL is invalid.")

    try:
        license_evidence = fetch_pinned_license_evidence(
            repository_url=repository_url, commit_sha=commit_sha
        )
        if license_evidence.get("license_file_found") is not True:
            return {
                "status": "blocked_license_evidence_missing",
                "source_id": source_id,
                "repository_url": repository_url,
                "commit_sha": commit_sha.lower(),
                "license_evidence": license_evidence,
                "content_fetched": False,
                "reuse_approved": False,
                "execution_allowed": False,
                "human_review_required": True,
            }

        candidate = fetch_pinned_text_candidate(
            repository_url=repository_url,
            commit_sha=commit_sha,
            file_path=normalized_path,
            license_spdx=license_spdx.strip(),
            source_kind="documentation",
        )
        review = build_license_review_checklist(candidate, license_evidence)
        if review.get("evidence_match") is not True:
            raise ResearchSourceError("Pinned license evidence did not match the retrieved source candidate.")
    except (TypeError, ValueError, RuntimeError) as exc:
        raise ResearchSourceError(f"Pinned quant source intake failed: {exc}") from exc

    return {
        "status": "candidate_pending_human_review",
        "source_id": source_id,
        "candidate": candidate,
        "license_evidence": license_evidence,
        "license_review": review,
        "content_fetched": True,
        "content_digest": candidate["content_sha256"],
        "commit_sha": candidate["commit_sha"],
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "reuse_approved": False,
        "automatic_copy_allowed": False,
        "execution_allowed": False,
        "human_review_required": True,
        "note": "Pinned text and root license evidence were retrieved for review only. The SPDX value remains a caller assertion; no license compatibility or reuse permission was determined.",
    }
