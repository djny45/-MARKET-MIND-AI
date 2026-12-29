"""Deterministic validation of model-reported research skill use.

This module validates traceability only. It does not prove semantic competence,
causal influence, factual correctness, or improved research outcomes.
"""
from __future__ import annotations

from typing import Any

MAX_SKILLS = 5
MAX_CLAIMS = 20
MAX_EVIDENCE_CHARS = 1200
MIN_EVIDENCE_CHARS = 24


def validate_skill_use_evidence(
    *,
    loaded_skills: list[dict[str, Any]],
    model_report: dict[str, Any] | None,
) -> dict[str, Any]:
    """Validate that reported skill IDs and excerpts match exact loaded content."""
    if not isinstance(loaded_skills, list) or len(loaded_skills) > MAX_SKILLS:
        raise ValueError("loaded_skills must be a list of at most five entries")
    if model_report is not None and not isinstance(model_report, dict):
        raise ValueError("model_report must be an object or None")

    loaded: dict[str, str] = {}
    for item in loaded_skills:
        if not isinstance(item, dict):
            raise ValueError("loaded skill entries must be objects")
        skill_id = item.get("skill_id")
        content = item.get("content")
        if not isinstance(skill_id, str) or not skill_id.strip() or skill_id in loaded:
            raise ValueError("loaded skill IDs must be unique non-empty strings")
        if not isinstance(content, str):
            raise ValueError("loaded skill content must be a string")
        loaded[skill_id] = content

    if model_report is None:
        return {
            "status": "not_reported",
            "model_claimed": False,
            "deterministically_supported": False,
            "independently_reviewed": False,
            "validated_claim_count": 0,
            "rejected_claim_count": 0,
            "claims": [],
            "limitations": "No structured model skill-use report was supplied.",
        }

    claims = model_report.get("claims", [])
    if not isinstance(claims, list) or len(claims) > MAX_CLAIMS:
        raise ValueError("model_report.claims must be a list of at most 20 entries")

    validated = []
    rejected = []
    for claim in claims:
        if not isinstance(claim, dict):
            raise ValueError("skill-use claims must be objects")
        skill_id = claim.get("skill_id")
        evidence = claim.get("evidence")
        if not isinstance(skill_id, str) or not isinstance(evidence, str):
            rejected.append({"reason": "invalid_claim_shape"})
            continue
        evidence = evidence.strip()
        if skill_id not in loaded:
            rejected.append({"skill_id": skill_id, "reason": "skill_not_loaded"})
            continue
        if not MIN_EVIDENCE_CHARS <= len(evidence) <= MAX_EVIDENCE_CHARS:
            rejected.append({"skill_id": skill_id, "reason": "evidence_length_invalid"})
            continue
        if evidence not in loaded[skill_id]:
            rejected.append({"skill_id": skill_id, "reason": "evidence_not_exact_loaded_excerpt"})
            continue
        validated.append({
            "skill_id": skill_id,
            "evidence": evidence,
            "status": "exact_excerpt_match",
        })

    claimed = bool(claims)
    supported = bool(validated) and not rejected and len(validated) == len(claims)
    return {
        "status": "deterministically_supported" if supported else (
            "partially_supported" if validated else "unsupported"
        ),
        "model_claimed": claimed,
        "deterministically_supported": supported,
        "independently_reviewed": False,
        "validated_claim_count": len(validated),
        "rejected_claim_count": len(rejected),
        "claims": validated,
        "rejected_claims": rejected,
        "review_status": "pending_independent_review",
        "limitations": (
            "Exact excerpt matching proves only that cited text exists in the loaded "
            "skill content. It does not prove the model followed it, applied it correctly, "
            "or improved the result."
        ),
    }
