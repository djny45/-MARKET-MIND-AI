# Quant research source adapter runtime

The `app.quant_research_sources` module provides a deterministic, reference-only adapter over `config/research_sources/quant_sources.json`.

## Local use

Run from `backend/`:

```python
from app.quant_research_sources import build_quant_research_plan, list_research_sources

print(list_research_sources())
plan = build_quant_research_plan(
    "Compare foundational statistics, order-book concepts, and quant engineering learning paths."
)
```

The plan can be handed to the existing research workflow authoring layer for operator review. It is a plan descriptor; it does not queue tasks or call the intelligence provider by itself.

## API integration contract

The routes are mounted through the existing `agent_council_router` in the FastAPI application:
- `GET /api/research/quant-sources` — registry metadata and explicit research-only flags.
- `POST /api/research/quant-sources/plan` — accepts `brief`, optional `source_ids`, and `max_specialists`; returns a deterministic workflow descriptor.
- `POST /api/research/quant-sources/dispatch` — queues one source-scoped task per selected source through the existing SQLite supervisor queue and assigns registered specialist worker templates.

The dispatch endpoint queues tasks; it does not execute them synchronously. The existing supervisor owns execution, retries, audit events, and task status. Each task receives source metadata only: no upstream repository contents are fetched, and no license is represented as verified. Do not add unauthenticated write routes. Persist outputs only through the existing human-review and audit path.

## Important limits

This adapter intentionally performs no HTTP fetch, web crawl, Git clone, notebook execution, C++ compilation, code import from upstream repositories, market-data retrieval, or trading. License status remains unverified until an explicit review of upstream and file-level terms. A valid citation proves only that an ID is registered; it does not prove source authenticity or claim correctness.


## Evidence-gated result recording

Completed specialist output can be passed to
`validate_and_record_quant_research_result(...)` in
`app.quant_research_sources`. The caller must supply:
- a `quant-research:` workflow ID;
- an artifact with a draft and structured claims;
- source records containing the actual supplied text or excerpt used for citation checks;
- the registered worker ID that owns the research candidate.

The helper runs the existing exact-excerpt citation audit, deterministic research-quality evaluation, and conservative evidence traceability audit. A source ID or URL without source text is insufficient. Unknown source IDs are rejected. Missing text, missing citations, non-matching excerpts, or incomplete reference coverage return `blocked_needs_evidence_review` and do not write worker memory.

Only a fully traceable result is appended as a `research_quality_learning_candidate` with `review_required=true`. It remains pending human review and is stored with partial quality status. Existing append-only review events govern its review status. Approval labels the candidate only; it does not train a model, activate a strategy, deploy code, or enable broker execution.

This helper does not retrieve source content. A future retrieval component must independently enforce source allowlisting, file-level license review, bounded content size, provenance, and safe non-execution before supplying source text.


## Pinned source intake for review

`prepare_pinned_quant_source_candidate(...)` connects the three-source registry to the existing GitHub pinned extraction and license-evidence modules. It accepts only a registered, enabled source ID, a full hexadecimal 40-character commit SHA, a safe repository-relative documentation path, and a caller-supplied SPDX assertion. Eligible content files are limited to `.md`, `.markdown`, `.rst`, `.txt`, and `.adoc`; absolute paths, traversal segments, and backslash separators are rejected before network access.

The intake retrieves the root-level license evidence at that same commit first. If no recognized root license file is found, it returns `blocked_license_evidence_missing` and does not fetch the requested content file. If evidence exists, it retrieves one bounded UTF-8 text file using the existing 50,000-byte extraction limit and creates the existing provenance-hashed source candidate and human-review checklist.

The SPDX value remains explicitly a caller assertion and must be one of the intake's supported SPDX identifiers (`Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `MIT`, or `MPL-2.0`) before any network retrieval begins. The human-review checklist must confirm that the retrieved license evidence matches the candidate's exact repository and commit; a mismatch blocks the intake. Matching license-file evidence does not establish legal compatibility, file-level licensing, or permission to reuse. The candidate remains pending human review; automatic copying, execution, model training, and strategy activation remain disabled. This helper is a service-layer integration and does not add an unauthenticated HTTP fetch endpoint.
