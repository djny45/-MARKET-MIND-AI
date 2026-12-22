"""Read-only research API for educational quantitative analytics.

No endpoint places orders, connects to brokers, or fabricates market data.
Inputs are caller-supplied numeric series, explicitly labelled simulations,
or validated observations from the existing five-market historical pipeline.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .quant_research import concepts, orchestration
from .quant_research import data as quant_data
from .quant_research.exports import build_research_report
from .quant_research.foundation import QuantResearchError
from .terminal_routes import require_user_role

router = APIRouter()

MAX_BODY_CHARS = 500_000


class ResearchRunRequest(BaseModel):
    objective: str = Field(min_length=3, max_length=500)
    payload: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] | None = None
    dataset: dict[str, Any] | None = None
    record: bool = True


class MethodRunRequest(BaseModel):
    parameters: dict[str, Any] = Field(default_factory=dict)


class ExportRequest(BaseModel):
    result: dict[str, Any]
    dataset: dict[str, Any] | None = None
    format: str = Field(default="json", max_length=10)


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


@router.get("/api/quant/datasets", dependencies=[Depends(require_user_role("viewer"))])
def quant_datasets(markets: str | None = None):
    try:
        groups = [part.strip().lower() for part in markets.split(",") if part.strip()] if markets else None
        return quant_data.available_market_symbols(groups)
    except QuantResearchError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/api/quant/datasets/history", dependencies=[Depends(require_user_role("viewer"))])
def quant_history(
    symbol: str = Query(min_length=1, max_length=32),
    interval: str = Query(default="1d"),
    limit: int = Query(default=500, ge=2, le=5000),
    min_observations: int = Query(default=20, ge=2, le=5000),
    max_age_seconds: float | None = None,
    market_group: str | None = None,
    allow_provider_fetch: bool = False,
):
    try:
        return quant_data.load_verified_history(
            symbol=symbol, interval=interval, limit=limit,
            min_observations=min_observations, max_age_seconds=max_age_seconds,
            market_group=market_group, allow_provider_fetch=allow_provider_fetch,
        )
    except QuantResearchError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/api/quant/run")
def quant_run(request: ResearchRunRequest):
    _check_size(request)
    payload = dict(request.payload)
    provenance = request.provenance
    dataset = None
    try:
        if request.dataset:
            spec = request.dataset
            dataset = quant_data.load_verified_history(
                symbol=str(spec.get("symbol") or ""),
                interval=str(spec.get("interval") or "1d"),
                limit=int(spec.get("limit") or 500),
                min_observations=int(spec.get("min_observations") or 20),
                max_age_seconds=spec.get("max_age_seconds"),
                market_group=spec.get("market_group"),
                allow_provider_fetch=bool(spec.get("allow_provider_fetch")),
            )
            payload.update({
                "prices": dataset["closes"],
                "returns": dataset["returns"],
                "spread": dataset["spread"],
                "s_scores": dataset["spread"],
            })
            provenance = {
                "source": dataset["provenance"]["provider_source"],
                "status": dataset["provenance"]["status"],
                "event_timestamp": dataset["observation_period"]["end"],
                "retrieval_timestamp": dataset["retrieval_timestamp"],
                "currency": dataset["provenance"]["currency"],
                "units": dataset["provenance"]["units"],
            }
        return orchestration.run_research_workflow(
            request.objective,
            payload=payload,
            provenance=provenance,
            record=request.record,
        )
    except QuantResearchError as exc:
        raise HTTPException(status_code=400 if not request.dataset else 503, detail=str(exc)) from exc


@router.post("/api/quant/method/{method}")
def quant_method(method: str, request: MethodRunRequest):
    _check_size(request)
    if method not in orchestration.METHOD_DISPATCH:
        raise HTTPException(status_code=404, detail="unknown research method")
    try:
        return orchestration.METHOD_DISPATCH[method](request.parameters)
    except (QuantResearchError, KeyError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/quant/export", dependencies=[Depends(require_user_role("viewer"))])
def quant_export(request: ExportRequest):
    _check_size(request)
    try:
        content, media_type, filename = build_research_report(
            request.result, dataset=request.dataset, fmt=request.format,
        )
    except QuantResearchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
