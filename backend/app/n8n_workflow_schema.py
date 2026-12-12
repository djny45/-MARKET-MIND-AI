"""Canonical DDL for the n8n workflow draft/review/import tables.

Single source of truth: previously ``n8n_workflow_lifecycle`` (drafts +
reviews) and ``n8n_reviewer_security`` (drafts + imports) each carried
their own copy of the ``n8n_workflow_drafts`` CREATE TABLE — identical in
columns but free to drift apart silently. Both modules now execute these
constants. Column definitions are byte-identical to the previous copies.
"""
from __future__ import annotations

N8N_WORKFLOW_DRAFTS_DDL = """CREATE TABLE IF NOT EXISTS n8n_workflow_drafts (
    draft_id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    title TEXT NOT NULL,
    workflow_json TEXT NOT NULL,
    workflow_sha256 TEXT NOT NULL,
    validation_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)"""

N8N_WORKFLOW_REVIEWS_DDL = """CREATE TABLE IF NOT EXISTS n8n_workflow_reviews (
    review_id TEXT PRIMARY KEY,
    draft_id TEXT NOT NULL UNIQUE,
    reviewer_label TEXT NOT NULL,
    reviewer_identity_verified INTEGER NOT NULL DEFAULT 0,
    decision TEXT NOT NULL,
    review_note TEXT NOT NULL,
    workflow_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(draft_id) REFERENCES n8n_workflow_drafts(draft_id)
)"""

N8N_WORKFLOW_IMPORTS_DDL = """CREATE TABLE IF NOT EXISTS n8n_workflow_imports (
    import_id TEXT PRIMARY KEY, draft_id TEXT NOT NULL UNIQUE,
    requested_by TEXT NOT NULL, status TEXT NOT NULL,
    remote_workflow_id TEXT, remote_workflow_name TEXT,
    active_state_verified INTEGER NOT NULL DEFAULT 0,
    error_code TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    FOREIGN KEY(draft_id) REFERENCES n8n_workflow_drafts(draft_id))"""

__all__ = [
    "N8N_WORKFLOW_DRAFTS_DDL",
    "N8N_WORKFLOW_IMPORTS_DDL",
    "N8N_WORKFLOW_REVIEWS_DDL",
]
