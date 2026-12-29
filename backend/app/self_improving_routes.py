"""FastAPI routes for agent introspection (self-model), self-auditing,
real-data claim scoring, human-reviewed improvement proposals, task-scoped
skill routing, and research-only quantum-inspired tools.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .agent_self_audit import latest_agent_self_audit, run_agent_self_audit
from .agent_self_learning import (
    build_agent_self_model,
    create_improvement_proposal,
    get_track_record,
    list_improvement_proposals,
    register_research_claim,
    review_improvement_proposal,
    score_pending_claims,
)
from .agent_skill_router import discover_skill_registry, route_skills_for_task
from .quantum_research import (
    quantum_amplitude_estimation_option_price,
    quantum_qubo_portfolio_optimize,
)
from .workers import list_workers

router = APIRouter(tags=["self-improving-agents"])
_WORKERS_BY_ID = {w["id"]: w for w in list_workers()}


class CreateProposalRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    lesson_summary: str = Field(..., min_length=1, max_length=2000)
    proposed_adjustment: str = Field(..., min_length=1, max_length=2000)
    evidence_task_ids: list[str] = Field(default_factory=list)


class ReviewProposalRequest(BaseModel):
    decision: str = Field(..., pattern="^(approved|rejected)$")
    reviewer: str = Field(..., min_length=1, max_length=120)
    review_note: str = Field(default="", max_length=1000)


class RegisterClaimRequest(BaseModel):
    worker_id: str = Field(..., min_length=1, max_length=64)
    symbol: str = Field(..., min_length=1, max_length=32)
    claim_type: str = Field(..., pattern="^(direction|level)$")
    horizon_hours: int = Field(default=24, ge=1, le=8760)
    expected_direction: str | None = Field(default=None)
    target_level: float | None = Field(default=None)
    baseline_price: float | None = Field(default=None)
    task_id: str | None = Field(default=None)
    source_hint: str | None = Field(default=None)


class ScoreClaimsRequest(BaseModel):
    worker_id: str | None = Field(default=None)
    realized_prices: dict[str, dict[str, Any]] | None = Field(default=None)


class QuantumAssetSeries(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    closes: list[float] = Field(..., min_length=3)
    source: str | None = Field(default=None)
    as_of: str | None = Field(default=None)


class QuantumPortfolioRequest(BaseModel):
    assets: list[QuantumAssetSeries] = Field(..., min_length=2, max_length=30)
    risk_aversion: float = Field(default=0.5, ge=0.0)
    max_selected: int | None = Field(default=None, ge=1)
    method: str = Field(default="qaoa_statevector")
    p_layers: int = Field(default=1, ge=1, le=3)
    seed: int = Field(default=42)


class QuantumOptionPricingRequest(BaseModel):
    spot: float = Field(..., gt=0)
    strike: float = Field(..., gt=0)
    rate: float = Field(...)
    volatility: float = Field(..., gt=0)
    time_to_expiry: float = Field(..., gt=0)
    option_type: str = Field(default="call", pattern="^(call|put)$")
    num_qubits: int = Field(default=5, ge=3, le=8)
    source: str = Field(default="operator_supplied_real_market_params")
    as_of: str | None = Field(default=None)


@router.get("/api/analytical-agents/{worker_id}/self")
def api_agent_self_model(worker_id: str):
    """Return persisted-data-only self-model (introspection) for an analytical agent."""
    try:
        return build_agent_self_model(worker_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/analytical-agents/{worker_id}/self-audit")
def api_get_agent_self_audit(worker_id: str):
    """Return the latest persisted periodic self-audit for an analytical agent."""
    if worker_id not in _WORKERS_BY_ID:
        raise HTTPException(status_code=404, detail=f"Unknown worker_id: {worker_id}")
    latest = latest_agent_self_audit(worker_id)
    return {
        "worker_id": worker_id,
        "latest_audit": latest,
        "status": "available" if latest is not None else "no_audit_recorded",
    }


@router.post("/api/analytical-agents/{worker_id}/self-audit")
def api_run_agent_self_audit(
    worker_id: str,
    recent_limit: int = Query(default=10, ge=1, le=50),
):
    """Run and persist a periodic self-audit of this agent's recent completed results."""
    if worker_id not in _WORKERS_BY_ID:
        raise HTTPException(status_code=404, detail=f"Unknown worker_id: {worker_id}")
    try:
        return run_agent_self_audit(worker_id, limit=recent_limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/analytical-agents/track-record")
def api_agent_track_record(
    worker_id: str | None = Query(default=None),
    department: str | None = Query(default=None),
):
    """Return persisted per-agent and per-department calibration track record."""
    try:
        return get_track_record(worker_id=worker_id, department=department)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/analytical-agents/claims")
def api_register_research_claim(req: RegisterClaimRequest):
    """Register a measurable direction/level claim for future real-data scoring."""
    try:
        return register_research_claim(
            worker_id=req.worker_id,
            symbol=req.symbol,
            claim_type=req.claim_type,
            horizon_hours=req.horizon_hours,
            expected_direction=req.expected_direction,
            target_level=req.target_level,
            baseline_price=req.baseline_price,
            task_id=req.task_id,
            source_hint=req.source_hint,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/analytical-agents/claims/score")
def api_score_pending_claims(req: ScoreClaimsRequest):
    """Score mature pending claims against realized real market data."""
    try:
        return score_pending_claims(
            worker_id=req.worker_id,
            realized_prices=req.realized_prices,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/analytical-agents/proposals")
def api_list_proposals(
    worker_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    """List agent lesson/strategy improvement proposals in the human review queue."""
    try:
        proposals = list_improvement_proposals(
            worker_id=worker_id, status=status, limit=limit
        )
        return {
            "count": len(proposals),
            "human_review_required": True,
            "auto_apply": False,
            "proposals": proposals,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/analytical-agents/{worker_id}/proposals")
def api_create_proposal(worker_id: str, req: CreateProposalRequest):
    """Create a pending_review lesson/adjustment proposal (never auto-applied)."""
    try:
        return create_improvement_proposal(
            worker_id=worker_id,
            title=req.title,
            lesson_summary=req.lesson_summary,
            proposed_adjustment=req.proposed_adjustment,
            evidence_task_ids=req.evidence_task_ids,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/analytical-agents/proposals/{proposal_id}/review")
def api_review_proposal(proposal_id: str, req: ReviewProposalRequest):
    """Explicit human approval or rejection of a pending improvement proposal."""
    try:
        return review_improvement_proposal(
            proposal_id,
            decision=req.decision,
            reviewer=req.reviewer,
            review_note=req.review_note,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/analytical-agents/skills/route")
def api_route_skills(
    brief: str = Query(..., min_length=1, max_length=2000),
    department: str = Query(default=""),
    max_skills: int = Query(default=3, ge=1, le=5),
):
    """Preview task-scoped skill routing (loads only relevant playbooks, never all)."""
    routing = route_skills_for_task(brief=brief, department=department, max_skills=max_skills)
    return {
        "brief": brief,
        "department": department,
        "catalog_total_skills": routing["registry_size"],
        "routed_count": routing["selected_count"],
        "routed_skills": routing["selected_skills"],
        "selected_skill_ids": routing["selected_skill_ids"],
        "policy": "task_scoped_relevant_skills_only",
    }


@router.post("/api/research/quantum/portfolio")
def api_quantum_portfolio(req: QuantumPortfolioRequest):
    """Classical simulation of QUBO/QAOA portfolio optimization on real supplied closes (research-only)."""
    try:
        return quantum_qubo_portfolio_optimize(
            [a.model_dump() for a in req.assets],
            risk_aversion=req.risk_aversion,
            max_selected=req.max_selected,
            method=req.method,
            p_layers=req.p_layers,
            seed=req.seed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/research/quantum/option-pricing")
def api_quantum_option_pricing(req: QuantumOptionPricingRequest):
    """Classical simulation of QAE option pricing vs Black-Scholes (research-only)."""
    try:
        return quantum_amplitude_estimation_option_price(
            spot=req.spot,
            strike=req.strike,
            rate=req.rate,
            volatility=req.volatility,
            time_to_expiry=req.time_to_expiry,
            option_type=req.option_type,
            num_qubits=req.num_qubits,
            source=req.source,
            as_of=req.as_of,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
