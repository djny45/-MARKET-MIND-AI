# External Quant Research Source Orchestration

Status: **design/registry integration only**. This change registers three external repositories as governed research sources. It does not vendor their code, run their notebooks, build a live order book, fetch market data, or change the application runtime.

## Objective

Orchestrate the three sources through the existing directed research-workflow model and the shared intelligence core. They are complementary evidence and learning inputs, not three autonomous agents or independent models.

## Source roles

| Source ID | Repository | Orchestrated role | Permitted use in this integration |
| --- | --- | --- | --- |
| `quantfinance_training` | [CharmersTraining/QuantFinance](https://github.com/CharmersTraining/QuantFinance) | Quantitative methods reference | Curated links and human-reviewed study references for statistics, regression, PCA, Bayesian methods and time-series topics. |
| `orderbook_reference` | [Tzadiko/Orderbook](https://github.com/Tzadiko/Orderbook) | Market-microstructure reference | Architecture and learning reference for limit-order-book data structures and matching concepts. Any future executable adaptation must be independently implemented, tested and isolated using synthetic fixtures. |
| `quant_developer_resources` | [cybergeekgyan/Quant-Developers-Resources](https://github.com/cybergeekgyan/Quant-Developers-Resources) | Quant engineering knowledge index | Curated links to developer topics, interview material, tools and learning resources. |

The repository names, default branches and URLs are recorded in `config/research_sources/quant_sources.json`. License status is deliberately marked **unverified** until each upstream repository's current license and the terms of individual assets are reviewed. Do not copy, vendor, redistribute, or execute upstream content based only on this registry.

## Orchestration graph

```mermaid
flowchart TD
    A[Research brief] --> B[Workflow planner]
    B --> C[Source registry resolver]
    C --> D[License and policy gate]
    D --> E1[QuantFinance reference adapter]
    D --> E2[Orderbook reference adapter]
    D --> E3[Quant developer resources adapter]
    E1 --> F[Normalize source metadata]
    E2 --> F
    E3 --> F
    F --> G[Provenance and quality validation]
    G --> H[Specialist research workers]
    H --> I[Shared intelligence core: synthesize supplied evidence]
    I --> J[Human review]
    J --> K[Persist reviewed research artifact]
```

### Stage contracts

1. **Research brief** — explicit question, scope, requested output and optional user-supplied data.
2. **Source registry resolver** — resolves only the three allowlisted source IDs; no arbitrary repository execution.
3. **License and policy gate** — checks repository license, file-level notices, attribution and intended use. Unknown or incompatible terms block copying and execution; link-only reference remains available.
4. **Reference adapters** — emit source metadata and approved excerpts/notes only. They do not execute external notebooks, compile upstream code, connect to exchanges, or make network requests at runtime in this initial integration.
5. **Normalization** — standard envelope: `source_id`, `source_url`, `upstream_ref`, `retrieved_at`, `content_kind`, `license_review_status`, `attribution`, `content_digest`, `limitations`.
6. **Quality and provenance validation** — reject missing source identifiers, unreviewed redistribution, malformed timestamps and unsupported claims. Preserve uncertainty and source limitations.
7. **Specialist workers** — route study questions to quant-methods, microstructure or quant-engineering profiles. These are worker profiles using the existing shared intelligence core, not new models.
8. **Synthesis** — summarize only supplied, traceable material; distinguish upstream statements, independent calculations and model interpretation.
9. **Human review** — review and approve the artifact before it is treated as durable project knowledge.

## Example workflow brief

```json
{
  "title": "Quant research foundations review",
  "brief": "Create a source-traceable study brief covering statistical methods, limit-order-book concepts, and quant engineering resources. Use only approved references and identify gaps.",
  "source_ids": [
    "quantfinance_training",
    "orderbook_reference",
    "quant_developer_resources"
  ],
  "max_specialists": 3,
  "execution_mode": "reference_only",
  "require_human_review": true
}
```

This is a workflow specification, not a claim that a new endpoint or automatic repository crawler has been implemented.

## Safety, licensing and operational boundaries

- Keep the platform's existing `broker_execution: false` boundary intact.
- No brokerage credentials, wallets, order routing, exchange connectivity or live order placement.
- No automated strategy deployment or financial recommendations.
- Do not describe the C++ order-book reference as a production exchange engine.
- Do not treat educational notebooks or interview notes as validated quantitative research.
- Do not infer a license from public GitHub visibility. Re-check upstream license files and asset-level terms before copying any material.
- Store provenance with every derived research note. A URL alone is not proof that a claim is supported.
- Use synthetic fixtures for any future parser, data-structure or algorithm tests.
- External source failures must fail closed for that source and must not fabricate substitute content.

## Acceptance checklist

- [x] Three upstream repositories registered with stable source IDs and canonical URLs.
- [x] Research roles and orchestration stages documented.
- [x] License review required before copying or execution.
- [x] Existing shared-core and specialist-worker architecture reused conceptually.
- [x] Research-only boundary and human-review gate documented.
- [ ] Implement adapters against the repository's existing workflow contracts.
- [ ] Add schema validation and tests for source registry and provenance envelope.
- [ ] Verify license metadata and attribution for every intended asset.
- [ ] Run backend tests, frontend build and CI after runtime implementation.

## Current status

This PR adds the source registry and orchestration specification only. Runtime adapters, UI controls, task routing changes and automated tests remain follow-up implementation work and must not be represented as completed.
