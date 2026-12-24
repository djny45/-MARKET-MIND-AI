"""HTTP surface for the allowlisted research skill catalog.

Kept separate from ``skill_catalog`` so the registry stays a pure data module.
Route order matters: the literal ``/api/skills/integrity`` path must be
registered before ``/api/skills/{skill_id}``.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from .skill_catalog import list_skills, load_skill
from .skill_integrity import full_integrity_report
from .skill_runtime_audit import skill_runtime_audit

router = APIRouter()


@router.get("/api/skills")
def skills() -> dict[str, Any]:
    """List the allowlisted research playbooks available to worker profiles."""
    return {
        "count": len(list_skills()),
        "skills": list_skills(),
        "execution": {"paper_trading": False, "broker_execution": False},
    }


@router.get("/api/skills/integrity")
def skill_integrity_report() -> dict[str, Any]:
    """Read-only catalog/reference/worker integrity report."""
    return full_integrity_report()


@router.get("/api/skills/runtime-audit")
def skill_runtime_audit_report() -> dict[str, Any]:
    """Read-only worker assignment/loadability audit; execution is not inferred."""
    return skill_runtime_audit()


@router.get("/api/skills/{skill_id}")
def skill_detail(skill_id: str) -> dict[str, Any]:
    """Load one allowlisted research playbook; unknown/broker skills are rejected."""
    try:
        return load_skill(skill_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Research skill not found") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Research skill file is unavailable") from exc
