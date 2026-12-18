"""API routes for governed external quant research source planning."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .quant_research_sources import (
    ResearchSourceError,
    build_quant_research_plan,
    list_research_sources,
    enqueue_quant_research_plan,
)

router = APIRouter(prefix="/api/research/quant-sources", tags=["quant-research-sources"])


class QuantResearchPlanRequest(BaseModel):
    brief: str = Field(min_length=1, max_length=4000)
    source_ids: list[str] | None = Field(default=None, max_length=3)
    max_specialists: int = Field(default=3, ge=1, le=3)


@router.get("")
def get_quant_research_sources():
    """List the allowlisted reference sources and their license-review state."""
    try:
        return {
            "sources": list_research_sources(),
            "execution_mode": "reference_only",
            "research_only": True,
            "broker_execution": False,
        }
    except ResearchSourceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/plan")
def create_quant_research_plan(request: QuantResearchPlanRequest):
    """Build a deterministic plan; this endpoint does not queue or execute it."""
    try:
        return build_quant_research_plan(
            request.brief,
            request.source_ids,
            max_specialists=request.max_specialists,
        )
    except ResearchSourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



@router.post("/dispatch")
def dispatch_quant_research_plan(request: QuantResearchPlanRequest):
    """Queue one source-scoped task per selected source through the existing supervisor queue."""
    try:
        return enqueue_quant_research_plan(
            request.brief,
            request.source_ids,
            max_specialists=request.max_specialists,
        )
    except ResearchSourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
