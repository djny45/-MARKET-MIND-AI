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

The plan endpoint does not enqueue or execute work. To connect it to the task queue, use the existing authenticated research-task and review lifecycle rather than adding a parallel queue. Do not add unauthenticated write routes. Persist outputs only through the existing human-review and audit path.

## Important limits

This adapter intentionally performs no HTTP fetch, web crawl, Git clone, notebook execution, C++ compilation, code import from upstream repositories, market-data retrieval, or trading. License status remains unverified until an explicit review of upstream and file-level terms. A valid citation proves only that an ID is registered; it does not prove source authenticity or claim correctness.
