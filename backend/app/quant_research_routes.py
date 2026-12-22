"""Read-only research API for educational quantitative analytics.

No endpoint places orders, connects to brokers, or fabricates market data.
Inputs are caller-supplied numeric series or explicitly labelled simulations.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .quant_research import concepts, orchestration
from .quant_research.foundation import QuantResearchError

router = APIRouter()

MAX_BODY_CHARS = 500_000


class ResearchRunRequest(BaseModel):
    objective: str = Field(min_length=3, max_length=500)
    payload: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] | None = None
    record: bool = True


class MethodRunRequest(BaseModel):
    parameters: dict[str, Any] = Field(default_factory=dict)


def _check_size(body: BaseModel) -> None:
    if len(body.model_dump_json()) > MAX_BODY_CHARS:
        raise HTTPException(status_code=413, detail="research payload too large")


@router.get("/api/quant/capabilities")
def quant_capabilities():
    return orchestration.list_capabilities()


@router.get("/api/quant/concepts")
def quant_concepts():
    return {"count": len(concepts.CONCEPTS), "concepts": concepts.list_concepts()}


@router.get("/api/quant/concepts/{slug}")
def quant_concept_detail(slug: str):
    try:
        return concepts.concept_detail(slug)
    except QuantResearchError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/quant/run")
def quant_run(request: ResearchRunRequest):
    _check_size(request)
    try:
        return orchestration.run_research_workflow(
            request.objective,
            payload=request.payload,
            provenance=request.provenance,
            record=request.record,
        )
    except QuantResearchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/quant/method/{method}")
def quant_method(method: str, request: MethodRunRequest):
    _check_size(request)
    if method not in orchestration.METHOD_DISPATCH:
        raise HTTPException(status_code=404, detail="unknown research method")
    try:
        return orchestration.METHOD_DISPATCH[method](request.parameters)
    except (QuantResearchError, KeyError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
