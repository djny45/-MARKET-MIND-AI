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

The existing FastAPI layer can expose these functions behind its existing authenticated research routes:
- `list_research_sources()` — registry metadata.
- `build_quant_research_plan(brief, source_ids, max_specialists)` — deterministic workflow descriptor.
- `validate_research_artifact(artifact, source_ids)` — citation allowlist check.

Do not add unauthenticated write routes. Persist outputs only through the existing human-review and audit path.

## Important limits

This adapter intentionally performs no HTTP fetch, web crawl, Git clone, notebook execution, C++ compilation, code import from upstream repositories, market-data retrieval, or trading. License status remains unverified until an explicit review of upstream and file-level terms. A valid citation proves only that an ID is registered; it does not prove source authenticity or claim correctness.
