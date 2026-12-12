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
