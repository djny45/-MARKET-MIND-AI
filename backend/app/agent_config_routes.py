"""HTTP surface for append-only per-worker configuration versions.

The underlying ``agent_config`` module is a record-keeping boundary: writing a
version does not change runtime behavior. Reads and writes require the
operator role when user auth is enabled; local development stays open,
consistent with the rest of the API. The authenticated principal is recorded
as actor rather than trusting a caller-supplied identity.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .agent_config import (
    current_config,
    get_config_version,
    list_config_versions,
    record_config_version,
)
from .authorization import require_role as require_user_role

router = APIRouter()


class ConfigVersionRequest(BaseModel):
    config: dict[str, Any]
    source_kind: str
    source_ref: str = Field(min_length=1, max_length=300)
    rationale: str = Field(default="", max_length=2000)


def _actor_name(principal: Any) -> str:
    if isinstance(principal, dict):
        username = principal.get("username")
        if isinstance(username, str) and username.strip():
            return username.strip()
    return "local-operator"


@router.get("/api/workers/{worker_id}/config-versions")
def api_list_config_versions(
    worker_id: str,
    limit: int = 50,
    _principal: Any = Depends(require_user_role("operator")),
):
    try:
        return list_config_versions(worker_id, limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/workers/{worker_id}/config-versions/current")
def api_current_config(
    worker_id: str,
    _principal: Any = Depends(require_user_role("operator")),
):
    try:
        return {"worker_id": worker_id, "current": current_config(worker_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/workers/{worker_id}/config-versions/{version}")
def api_get_config_version(
    worker_id: str,
    version: int,
    _principal: Any = Depends(require_user_role("operator")),
):
    try:
        record = get_config_version(worker_id, version)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail="configuration version not found")
    return record


@router.post("/api/workers/{worker_id}/config-versions")
def api_record_config_version(
    worker_id: str,
    request: ConfigVersionRequest,
    principal: Any = Depends(require_user_role("operator")),
):
    try:
        return record_config_version(
            worker_id,
            request.config,
            source_kind=request.source_kind,
            source_ref=request.source_ref,
            actor=_actor_name(principal),
            rationale=request.rationale,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
