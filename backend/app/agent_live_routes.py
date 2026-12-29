"""Authenticated HTTP surface for the activated research-agent runtime.

All routes are research-only and reuse the existing deny-by-default
authorization policy. They expose real runtime telemetry, health checks,
queued task submission/dispatch, heartbeats, executed skills and supervisor
delegation. No endpoint exposes credentials, trading actions or fabricated
agent status.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import agent_live_runtime as live
from .analytical_agent_tasks import dispatch_queued_research_tasks, get_research_task
from .authorization import require_role

router = APIRouter()


class LiveTaskRequest(BaseModel):
    worker_id: str | None = None
    brief: str = Field(min_length=1, max_length=live.MAX_BRIEF_CHARS)
    data: dict[str, Any] | list[Any] | None = None
    tools: list[str] | None = None
    skills: list[str] | None = None
    idempotency_key: str | None = Field(default=None, max_length=200)
    max_attempts: int = Field(default=2, ge=1, le=3)
    timeout_seconds: float = Field(default=live.DEFAULT_TASK_TIMEOUT_SECONDS, ge=1, le=120)


class HeartbeatRequest(BaseModel):
    process_id: int | None = Field(default=None, ge=1, le=2**31 - 1)
    state: str = "running"
    active_task_id: str | None = None


class DispatchRequest(BaseModel):
    limit: int = Field(default=10, ge=1, le=100)
    max_concurrency: int = Field(default=2, ge=1, le=8)


class CohortActivationRequest(BaseModel):
    limit: int = Field(default=20, ge=1, le=20)
    max_concurrency: int = Field(default=2, ge=1, le=4)


class CollaborationRequest(BaseModel):
    brief: str = Field(min_length=1, max_length=live.MAX_BRIEF_CHARS)
    specialist_ids: list[str] = Field(min_length=2, max_length=5)
    data: dict[str, Any] | None = None
    validation_worker_id: str = "worker_019"
    max_concurrency: int = Field(default=2, ge=1, le=4)


class DelegationRequest(BaseModel):
    brief: str = Field(min_length=1, max_length=live.MAX_BRIEF_CHARS)
    max_subtasks: int = Field(default=2, ge=1, le=live.MAX_SUBTASKS)
    depth: int = Field(default=0, ge=0, le=live.MAX_DELEGATION_DEPTH - 1)


@router.get("/api/agent-live/telemetry", dependencies=[Depends(require_role("viewer"))])
def agent_live_telemetry(worker_id: str | None = None, limit: int = 50):
    try:
        return live.agent_runtime_telemetry(worker_id, limit=limit)
    except live.AgentLiveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/agent-live/skills", dependencies=[Depends(require_role("viewer"))])
def agent_live_skills(limit: int = 100):
    """Return only actually recorded skill executions, not catalog registrations."""
    telemetry = live.agent_runtime_telemetry(limit=limit)
    return {
        "executed_count": sum(1 for s in telemetry["skill_executions"] if s.get("status") == "EXECUTED"),
        "failed_count": sum(1 for s in telemetry["skill_executions"] if s.get("status") == "FAILED"),
        "executions": telemetry["skill_executions"],
        "boundary": "registered_catalog_skills_are_not_counted_as_executed",
    }


@router.get("/api/agent-live/workers/{worker_id}", dependencies=[Depends(require_role("viewer"))])
def agent_live_worker(worker_id: str):
    try:
        return live.agent_runtime_telemetry(worker_id)
    except live.AgentLiveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/agent-live/workers/{worker_id}/health")
def agent_live_health(worker_id: str, _actor: Any = Depends(require_role("analyst"))):
    try:
        return live.health_check_agent(worker_id)
    except live.AgentLiveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/agent-live/workers/{worker_id}/heartbeat")
def agent_live_heartbeat(worker_id: str, request: HeartbeatRequest,
                         _actor: Any = Depends(require_role("analyst"))):
    try:
        return live.record_heartbeat(
            worker_id, process_id=request.process_id,
            state=request.state, active_task_id=request.active_task_id,
        )
    except live.AgentLiveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/agent-live/tasks", status_code=202)
def agent_live_submit_task(request: LiveTaskRequest, worker_id: str | None = None,
                           _actor: Any = Depends(require_role("analyst"))):
    """Submit a live research task; worker_id may be supplied in the body."""
    body = request.model_dump()
    target = body.pop("worker_id", None) or worker_id
    if not isinstance(target, str) or not target:
        raise HTTPException(status_code=422, detail="worker_id is required")
    try:
        return live.enqueue_live_research_task(
            target, request.brief, data=request.data, tools=request.tools,
            skills=request.skills, idempotency_key=request.idempotency_key,
            max_attempts=request.max_attempts, timeout_seconds=request.timeout_seconds,
        )
    except live.AgentLiveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/agent-live/tasks/dispatch")
def agent_live_dispatch(request: DispatchRequest, _actor: Any = Depends(require_role("analyst"))):
    """Dispatch one bounded queued-task snapshot on the existing supervisor."""
    try:
        return dispatch_queued_research_tasks(limit=request.limit, max_concurrency=request.max_concurrency)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/agent-live/tasks/{task_id}", dependencies=[Depends(require_role("viewer"))])
def agent_live_task_detail(task_id: str):
    task = get_research_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Agent task not found")
    return task


@router.post("/api/agent-live/activate/cohort")
def agent_live_activate_cohort(request: CohortActivationRequest,
                               _actor: Any = Depends(require_role("analyst"))):
    try:
        return live.activate_agent_cohort(limit=request.limit, max_concurrency=request.max_concurrency)
    except live.AgentLiveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/agent-live/recover")
def agent_live_recover(_actor: Any = Depends(require_role("analyst"))):
    try:
        return live.recover_stale_live_workers()
    except live.AgentLiveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/agent-live/tasks/{task_id}/diagnostics", dependencies=[Depends(require_role("viewer"))])
def agent_live_task_diagnostics(task_id: str):
    try:
        return live.live_task_diagnostics(task_id)
    except live.AgentLiveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/agent-live/collaborate")
def agent_live_collaborate(request: CollaborationRequest,
                           _actor: Any = Depends(require_role("analyst"))):
    try:
        return live.run_collaborative_research(
            request.brief, specialist_ids=request.specialist_ids,
            data=request.data, validation_worker_id=request.validation_worker_id,
            max_concurrency=request.max_concurrency,
        )
    except live.AgentLiveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/agent-live/supervisor/{task_id}/delegate")
def agent_live_delegate(task_id: str, request: DelegationRequest,
                        _actor: Any = Depends(require_role("analyst"))):
    try:
        return live.supervisor_delegate(task_id, request.brief,
                                        max_subtasks=request.max_subtasks, depth=request.depth)
    except live.AgentLiveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
