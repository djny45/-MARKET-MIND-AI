"""Worker registry / intelligence-core status routes.

Extracted from ``main.py`` without changing paths, request/response
shapes, status codes, or error mapping (following the
operational_routes / market_data_routes / market_audit_routes pattern).
Function and model names are preserved, so OpenAPI operation IDs and
direct-import consumers are unaffected apart from the module path.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .intelligence_core import (
    IntelligenceCoreError,
    intelligence_core_status,
    synthesize_research,
)
from .worker_registry import evaluate_registry, registry_manifest
from .worker_runtime import worker_runtime_status
from .workers import list_workers

router = APIRouter()


class ResearchSynthesisRequest(BaseModel):
    research: dict[str, Any]


@router.get("/api/worker-registry")
def worker_registry():
    """Return the versioned 550-profile registry manifest and integrity evaluation."""
    return {"manifest": registry_manifest(), "evaluation": evaluate_registry()}


@router.get("/api/intelligence-core")
def intelligence_core():
    """Report shared-core provider configuration without probing or loading a model."""
    try:
        return intelligence_core_status()
    except IntelligenceCoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/intelligence-core/health")
def intelligence_core_health():
    """Bounded active provider health check; safe in offline/deterministic mode."""
    from .intelligence_core import check_provider_health

    return check_provider_health()


@router.post("/api/intelligence-core/synthesize")
def intelligence_core_synthesis(request: ResearchSynthesisRequest):
    """Run optional bounded synthesis on caller-supplied research JSON only."""
    try:
        return synthesize_research(request.research)
    except IntelligenceCoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/worker-runtime")
def worker_runtime():
    """Report specialist routing coverage and the actual inference/execution boundary."""
    return worker_runtime_status()


@router.get("/api/workers")
def workers(department: str | None = None, limit: int = 550):
    items = list_workers()
    if department:
        items = [w for w in items if w["department"] == department]
    return {"count": len(items[:max(1, min(limit, 550))]), "workers": items[:max(1, min(limit, 550))]}

@router.get("/api/agent-governance/overview")
def agent_governance_overview():
    """Read-only chief-supervisor view of the specialist-agent fleet."""
    from collections import Counter
    from .analytical_agent_runtime import runtime_manifest
    from .analytical_agent_tasks import (
        agent_research_quality_performance,
        agent_supervisor_recommendations,
        agent_task_performance,
    )

    profiles = list_workers()
    departments = Counter(
        worker.get("department", "unknown") for worker in profiles
    )
    task_metrics = agent_task_performance(limit=550)
    quality_metrics = agent_research_quality_performance(limit=550)
    recommendations = agent_supervisor_recommendations(limit=550)

    task_agents = task_metrics.get("agents", {})
    quality_agents = quality_metrics.get("agents", {})
    observed_ids = set(task_agents) | set(quality_agents)
    return {
        "organization": {
            "chief_supervisor": "central_governance",
            "worker_profile_count": len(profiles),
            "department_count": len(departments),
            "departments": [
                {"department": name, "worker_count": count}
                for name, count in sorted(departments.items())
            ],
        },
        "fleet_observability": {
            "agents_with_task_or_quality_records": len(observed_ids),
            "agents_without_performance_records": max(0, len(profiles) - len(observed_ids)),
            "task_metrics": task_metrics,
            "quality_metrics": quality_metrics,
        },
        "supervisor_review": recommendations,
        "self_improvement": {
            "runtime_manifest": runtime_manifest(),
            "capabilities": {
                "self_observation": "partial_existing_task_and_memory_records",
                "self_evaluation": "partial_advisory_metrics_only",
                "self_learning": "reviewed_feedback_and_memory_scaffolding",
                "self_improvement": "proposal_validation_only",
                "self_updating": "not_enabled_approval_and_rollback_pipeline_missing",
            },
            "autonomous_model_weight_training": False,
            "production_self_update": False,
        },
        "governance_enforcement": {
            "implemented": False,
            "agent_permission_changes": False,
            "automatic_restriction": False,
            "reason": (
                "This endpoint is an observational dashboard API. Existing "
                "supervisor recommendations are advisory and do not change "
                "dispatch eligibility or tool permissions."
            ),
        },
        "execution_boundary": {
            "research_only": True,
            "paper_trading": False,
            "broker_execution": False,
        },
    }

