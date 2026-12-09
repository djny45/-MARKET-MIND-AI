# Master repository audit and delivery consolidation

Date: 2026-12-08

## Scope and evidence rule

This audit covers the preserved repository state at:

- Main: `6afaaa203b438b5fecaead8e61c8d73e53a69d19`
- PR #180: `fix/cloudflare-d1-history-contract` at
  `ed2cd5f297eaec2cc3472c65f22b2f4e175c9726`
- Phase 5: `feat/real-liquidity-terminal` at
  `5188982a828dd016a145ca9e7c9cbb0fc602afe5` before this audit document

A feature is marked operational only when supported by code inspection plus an
actual local test, CI run, or read-only deployed observation. Presence of a
file is not treated as operational proof.

No PR was merged or closed, no branch/worktree was deleted, no production
secret, migration, deployment or data write was changed.

## 1. Repository inventory

### Top-level architecture

| Area | Verified inventory |
|---|---|
| Backend | FastAPI app under `backend/app` (145 top-level Python modules), 228 backend test files. Imported OpenAPI surface at Phase 5 HEAD: **212 method routes across 200 paths** (127 GET, 82 POST, 2 DELETE, 1 PUT). Major route groups are in `main.py`, `terminal_routes.py`, `skill_routes.py`, `integration_status.py`, and `agent_council_api.py`. |
| Classic React frontend | `frontend/src` (21 files): `App.tsx`, `apiClient.ts`, `AuthPanel.tsx`, `DailyIntelligencePanel.tsx`, `FourMarketChart.tsx`, `FourMarketTerminal.tsx`, `IntelligencePanel.tsx`, `LearningLab.tsx`, `OperationsPanels.tsx`, `PriceChart.tsx`, `ResearchViews.tsx`, `SkillLibraryPanel.tsx`, agent panels, communication/coverage panels, env types and market utilities. Static public terminal pages are `frontend/public/market-terminal.html`, `terminal.html`, and `liquidity-terminal.js`. |
| 3D terminal | Separate Next.js app under `landing-pages/motion-ai-3d-terminal/src` (77 files), 13 panels, Three.js scene/shaders, and 16 server `route.ts` files: agents, agents/[id], backend, five-market, health, liquidity, market, research-bars, research/daily, research/derivatives, research/intelligence, research/market-structure, scan, signals, skills, skills/[skillId]. |
| Imported terminal snapshot | `landing-pages/motion-ai-3d-terminal-import` contains a second 53-file source snapshot. It differs from the active terminal and is audited in CI, but it is not the active 3D app. This is the largest duplicate application boundary. |
| Cloudflare Worker | `worker/research-history`: entry `src/index.ts`, constants in `src/constants.ts`, migration `0001_research_ohlcv_bars.sql`, tests, `verify-local.mjs`, `verify-production.mjs`, `wrangler.toml`. Only data route is `/api/terminal/research-bars` GET/POST. |
| Market-data adapters | Normalized adapters in `provider_adapters.py` (`yahoo-us-equities`, `yahoo-india-nse-bse`, `ecb-reference-rates`, `coingecko-public`, `binance-public-crypto`, `siftingio-commodities`) and public exchange intelligence in `exchange_intelligence.py` (`okx-public`, `coinbase-public`, `bybit-public`, `kraken-public`, `deribit-public`, `hyperliquid-public`, `alternative-sentiment`, `coingecko-gold-token`). Binance trade/depth WebSocket modules are separate in `binance_public_feed.py` and `binance_public_depth.py`. |
| Agent system | Registry/templates in `workers.py`/`worker_registry.py`; durable tasks/supervisor in `analytical_agent_tasks.py`; memory in `worker_memory.py`; shared intelligence in `intelligence_core.py`; contracts in `worker_contracts.py`/`worker_runtime.py`; daily orchestration in `daily_intelligence.py`; evaluation/promotion in `research_evaluation.py`, `research_benchmark*.py`, `skill_promotion.py`, `skill_cadence.py`; learning surfaces in `learning_engine.py` and `learning_feedback.py`. |
| Skills | `.agents/skills` contains 116 `SKILL.md` files; backend allowlisted catalog reports 326 entries including the 300-section pack. Skills are advisory content, not executable plugins. |
| Storage | Backend SQLite via `market_store.py` and module-owned tables; optional terminal PostgreSQL schema under the Next.js app; Cloudflare D1 Worker schema under `worker/research-history`. |
| CI/deployment | Three workflows: `quality.yml`, `github-pages.yml`, `n8n-skill-check.yml`. Quality jobs: Backend, Frontend, Docker Compose integration, Dependency audit, Trivy filesystem, Container image security, Real browser responsive tests, Optional Zulip notification. |
| Tests/evidence | Backend 228 test files; frontend 37 test files; 3D Node tests plus `researchBars.test.ts`; Worker tests; Playwright responsive/liquidity specs; extensive docs and `docs/external-evidence` JSON/screenshots. Older evidence counts are point-in-time and superseded where current CI differs. |

### Backend route groups (verified)

- Auth/admin/system: `/api/auth/*`, `/api/admin/users`, `/api/system/config`,
  `/api/environment-validation`, `/api/ops/status`, `/api/health`, `/api/ready`.
- Market terminal: `/api/terminal/five-market`, legacy `/api/terminal/four-market`,
  summaries, providers, bar intervals/ingest/history/analytics, provider policy,
  and main-owned `/api/terminal/research-bars`.
- Providers/intelligence: `/api/providers/status`, `/api/intelligence/*`,
  `/api/research/liquidity/snapshot`, `/api/research/derivatives/snapshot`,
  order-flow live/depth/footprint/book-imbalance, market structure, research
  tasks/findings/topics/skills, relay, backups and macro providers.
- Workers/agents: `/api/workers`, worker memory, analytical-agent tasks,
  supervisor status/dispatch/recovery/retry/cancel, learning feedback/proposals,
  staging experiments, quality dashboards, skills and integrity.
- Daily/communication: `/api/daily/*`, `/api/communication/*`, Zulip status.
- Research/data quality: market-data store/import/history/lineage/events,
  indicators, export/compare/source comparison, data quality, timeline,
  benchmarks, evidence audits, synthesis reviews and orchestration.

### Frontend application boundaries

- Classic React app calls FastAPI through `frontend/src/apiClient.ts` and
  component-local fetches. Extracted literal `/api/*` paths resolve to backend
  routes, including dynamic analytical-agent templates; the only apparent
  unmatched literal was the `/api/analytical-agents/` prefix, which is a prefix
  of existing templated routes.
- Static classic terminal pages call `liquidity-terminal.js`, which defaults to
  loopback FastAPI in development and the serving origin outside loopback.
- 3D app browser components call same-origin Next.js routes. Those routes proxy
  FastAPI or the Cloudflare Worker server-side. `/api/agents`, `/api/market`,
  `/api/signals`, and `/api/scan` are explicit unavailable stubs when no verified
  database/provider source exists.
- The imported terminal snapshot is a second full Next.js copy. It should remain
  archived/reference-only unless a separate decision promotes it.

### Cloudflare Worker contract

Implemented and locally tested:

- `GET /api/terminal/research-bars?symbol&interval&limit`
- `POST /api/terminal/research-bars?symbol&interval` with `{bars:[...]}`
- Bearer `API_TOKEN` required for both; missing/blank/malformed/wrong tokens
  fail closed before D1 access.
- Symbol pattern `^[A-Z0-9]{2,10}(/[A-Z0-9]{2,10})?$`, intervals
  `15m|1h|4h|1d`, limit 1–500 default 500, default interval `4h`.
- Canonical UTC timestamps, retrieved-at-not-before-event, finite positive OHLC,
  OHLC bounds, non-negative volume, non-blank source, historical status.
- One source per `(symbol, interval, timestamp)`; atomic batch upsert; read-back
  after POST; withheld rows with a warning if stored provenance validation fails.

## 2. Open PR consolidation

Counts at audit time:

- Open PRs: **17**
- Exact duplicate open PR pairs: **0**
- Clearly superseded PRs: **3** (#117, #137, #169)
- Logical stacks: **2** (#117→#118, #134→#135)
- PRs currently `CLEAN`: #180, #171, #155
- PRs `UNSTABLE` due checks: #169, #135, #129, #127, #118, #117
- PRs conflicting/dirty: #159, #139, #137, #134, #124, #123, #122, #116

| PR | Branch / exact head | Files | Exact-head CI | Recommendation |
|---|---|---:|---|---|
| #180 | `fix/cloudflare-d1-history-contract` / `ed2cd5f297ea` | 24 | 11 SUCCESS | **Retain; ready for review.** Independent D1 contract foundation. Do not merge without approval. |
| #171 | `docs/uploaded-market-lab-and-skills-review` / `8c6bc2998c09` | 3 | 11 SUCCESS | **Retain.** Independent docs; ready for docs review. |
| #169 | `feature/3d-terminal-verified-market-data-contract` / `653822e1ec2f` | 1 | 17 SUCCESS, 1 FAILURE | **Close as superseded after approval.** Static contract superseded by fail-closed main/Phase 5 real liquidity implementation. Preserve branch. |
| #159 | `feat/yahoo-finance-live-quotes` / `8b177adc9578` | 22 | 20 SUCCESS, conflicting | **Retain/revise in place; do not merge as unit.** Mixes n8n automation with Yahoo/4h/commodity behavior that conflicts with current contracts. |
| #155 | `docs/alltick-readonly-credential-boundary` / `5dd78d2d584a` | 1 | 11 SUCCESS | **Retain.** Independent docs; refresh stale references if needed before merge. |
| #139 | `feat/ops-event-driven-health-monitor` / `b9f34a1edb68` | 12 | 19 SUCCESS, conflicting | **Retain/rebase.** Distinct persistent provider lifecycle work, but schema/provider-health overlap with current code must be reconciled. |
| #137 | `feat/3d-terminal-orderflow-lab` / `8d0da08fc996` | 2 | 15 SUCCESS, 3 FAILURE, conflicting | **Close as superseded after approval.** Static placeholder superseded by real liquidity/derivatives panels. Preserve for design reference. |
| #135 | `feat/archive-staging-benchmark-payloads` / `9a73e1f97572` | 4 | 20 SUCCESS, 2 FAILURE | **Retain after #134.** Fix CI; complementary benchmark payload archive. |
| #134 | `security/enforce-append-only-benchmark-records` / `114c06da6004` | 7 | 4 SUCCESS, 2 FAILURE, conflicting | **Retain/fix first.** Append-only enforcement is still absent from main. |
| #129 | `docs/commodity-market-data-readiness` / `07fea3a26d63` | 1 | 9 SUCCESS, 4 FAILURE | **Retain/update.** Predates current SiftingIO commodity adapter. |
| #127 | `docs/clarify-research-only-runtime-boundary` / `0316e91b09cf` | 1 | 12 SUCCESS, 2 FAILURE | **Retain/update.** Valid docs intent; fix CI. |
| #124 | `feature/market-structure-event-contracts` / `9e8e537a4b2f` | 6 | 15 SUCCESS, 3 FAILURE, conflicting | **Retain/rebase/adapt.** Reimplement typed events/replay against current event semantics. |
| #123 | `feature/cloud-model-tier-routing` / `413c0cae2815` | 13 | 13 SUCCESS, 4 FAILURE, conflicting | **Retain/rebase.** Independent model-tier work; separate runtime/task churn during revision. |
| #122 | `fix/pr121-platform-symbol-storage` / `d5a682fd9d72` | 9 | 9 SUCCESS, 3 FAILURE, 1 NEUTRAL, conflicting | **Retain/revise; do not merge as-is.** Port only provider-symbol provenance/schema ideas onto current storage contracts. |
| #118 | `test/postgres-market-store-parity` / `fee2f379c106` | 12 | 2 SUCCESS, 4 FAILURE | **Canonical PostgreSQL PR.** Fix CI/rebase here. |
| #117 | `feat/postgres-market-store-foundation` / `f3b4897ec512` | 11 | 10 SUCCESS, 5 FAILURE | **Close as superseded by #118 after approval.** #118 contains the useful foundation plus newer parity tests; only #117's earlier parity-test commit is not an ancestor. |
| #116 | `deploy/vercel-fastapi-bootstrap` / `fb3cbeb3e518` | 7 | 11 SUCCESS, conflicting | **Retain on hold.** Deployment architecture must be reconciled with #118 and current Vercel/FastAPI topology. |

Dependency notes:

- All open PRs target `main`; there are no formal stacked PR bases.
- Logical stack 1: #117 → #118 (PostgreSQL). Continue only #118.
- Logical stack 2: #134 → #135 (benchmark governance). Review #134 first.
- Phase 5 (`feat/real-liquidity-terminal`) contains cherry-picked equivalents of
  most PR #180 commits plus additional liquidity/derivatives/daily/3D work. It
  is not an open PR. Recommended order after approval: land #180 first, then
  reconcile/rebase Phase 5 separately. Do not merge Phase 5 into #180.

## 3. Integration audit

### FastAPI ↔ React frontend

- Literal API paths extracted from `frontend/src` resolve to backend templates;
  no missing backend route was found. Dynamic analytical-agent paths resolve to
  existing templated routes.
- Authenticated writes are role-gated centrally by
  `UserSessionAuthMiddleware`/`authorization.required_role_for_path`, with a
  narrow viewer-write allowlist for owned workspace/watchlist operations.
- Classic static terminal now uses same-origin API outside loopback and loopback
  FastAPI in development. CORS defaults include loopback preview origins;
  production must set exact `FRONTEND_ORIGINS`.

### Next.js 3D terminal ↔ FastAPI

- `/api/backend` probes `/api/health`, `/api/workers`, `/api/providers/status`,
  and `/api/integrations/status`; all exist. The adapter also documents daily
  endpoints but the current probe does not call them.
- `/api/five-market` proxies `/api/terminal/five-market`.
- `/api/liquidity` proxies `/api/research/liquidity/snapshot`.
- `/api/research/derivatives` proxies `/api/research/derivatives/snapshot`.
- `/api/research/daily` composes `/api/daily/status` and
  `/api/daily/archive?include_reports=true`.
- `/api/research/intelligence` composes topics, providers, integrations and
  per-topic skill lookups.
- `/api/skills` and `/api/skills/[skillId]` proxy backend skill routes.
- `/api/agents`, `/api/market`, `/api/signals`, and `/api/scan` are explicit
  unavailable stubs when no verified source is configured. This is fail-closed,
  but the UI’s signal/agent panels therefore show unavailable rather than
  fabricated activity.

### Next.js terminal ↔ Cloudflare Worker

- Current code enforces exact approved host
  `market-mind-research-api.market-mind-research.workers.dev`, HTTPS only, no
  embedded credentials/query/fragment.
- It sends the Worker bearer only from server-side environment variables.
- It validates Worker identity (`symbol`, `interval`) and per-bar provenance
  before accepting rows.
- It uses a 25s timeout and fails closed on upstream errors.
- The reachable Vercel production build is stale: it still returns
  `backend-historical-research` and a workers.dev-rejection message, so it is not
  exercising this current contract.
- Deployed Worker response shape differs from the PR contract (extra
  `data_note`/`execution`, public `/health`), confirming deployment drift.

### Cloudflare Worker ↔ D1

- Binding name is consistently `RESEARCH_DB` in code and `wrangler.toml`.
- D1 primary key is `(symbol, interval, timestamp)`.
- Worker canonicalizes offset timestamps to UTC ISO form, so equivalent instants
  dedupe.
- D1 CHECKs enforce canonical UTC (`IS strftime(...)`), finite bounded OHLCV,
  positive low, non-negative volume, non-blank source, historical status and
  retrieved-at ordering.
- Batch writes are transactional in the Worker stub and local workerd test.
- Remote D1 schema/index/row count remain unverified without Cloudflare auth.

### Provider adapters ↔ normalized schema

- `MarketQuote` and `MarketDataBatch` require timezone-aware event and retrieval
  timestamps, `retrieved_at >= timestamp`, ordered unique bars and explicit
  status/source.
- LIVE/DELAYED require operator attestation of the exact source name; otherwise
  observations are downgraded to HISTORICAL.
- SYNTHETIC is restricted to reserved source `synthetic-fixture`.
- Provider capability manifests declare preferred status, attestation needs,
  observations, access mode and documentation. Runtime quality is reported
  separately and starts `not_observed`.
- OKX instrument routing now binds the requested `instId` and rejects mismatched
  returned symbols. Hyperliquid USD OI is explicitly derived; event time is
  explicitly null because the provider does not supply one.

### Agent runtime ↔ research storage

- Tasks are durable SQLite rows with claims, lease/heartbeat fencing, bounded
  dispatch, manual retry lineage and audit events.
- Memory is append-oriented per worker with quality status and source refs;
  ownership/role checks are in the API/middleware layer.
- Supervisor can be run as a separate Compose service (`agent-supervisor`), but
  a fresh runtime check showed `not_started`, no heartbeat and zero tasks. Code
  capability is not proof of a currently running production supervisor.

## 4. Security and data-integrity findings

### Critical / high

1. **Deployed Worker fail-open read path.** Read-only GETs without valid auth
   returned HTTP 200 with an old response shape. This is a deployed-source
   discrepancy, not present in repository branches. Replacing the Worker
   requires explicit approval.
2. **Production Vercel build is stale.** It rejects the current Worker origin
   with old backend logic and reports the history URL unconfigured, so the
   intended Vercel→Worker→D1 path is not operating from the reachable build.
3. **Remote D1 state unverified.** No authenticated account/D1 read was possible
   in this session; migration/table/index/row count are not production-proven.

### Medium

4. **Source provenance was only a non-empty string in the Worker/D1 ingestion
   path.** Any authenticated caller could claim any source label. The optional
   `ALLOWED_INGESTION_SOURCES` allowlist is now implemented for POST ingestion
   and fails closed when unset/blank; signed provenance remains future work.
5. **SQLite/D1 duplicate semantics were divergent; now aligned before remote
   application.** SQLite and the revised D1 schema both preserve one observation
   per `(symbol, interval, timestamp, source)`. Existing remote state remains
   unverified until migration/deployment approval.
6. **Daily scheduler claim fencing was incomplete.** It has been remediated with
   a compare-and-swap claim, stale-claim reclaim, fenced completion and
   duplicate-cycle advancement without writing another archive revision.
7. **Daily consensus is always empty.** `run_daily_cycle` calls
   `consensus_from_findings([])`, so it honestly reports unavailable but does
   not aggregate findings.
8. **Daily quality scorecard is descriptive counts.** It does not actually call
   `research_quality_eval`/`research_evaluation`, despite the module docstring.

### Lower / operational

9. **Skill promotion proposals are in-memory.** Audit JSONL persists events, but
   pending proposals do not survive restart as first-class durable records.
10. **Version reporting inconsistency — fixed.** `skill_cadence.version_history()`
    now returns `1.0.0` for catalog IDs, matching
    `skill_promotion.get_skill_version()`.
11. **Duplicate terminal snapshot.** The imported snapshot is a second app copy
    with stale demo/synthetic semantics; CI audits it, but it must remain
    clearly archived and never promoted accidentally.
12. **Worker has no application-level rate limiting in-repository.** Cloudflare
    platform protections may exist externally, but they are not evidenced here.
    FastAPI has in-process and optional distributed rate-limit middleware.

### Source-provenance limitation and compatible solution

Current Worker validation (`normalizeBar`) and D1 CHECKs prove only that
`source` is a non-empty trimmed string. They do not prove that the named
provider produced the bar, that the payload schema matches that provider, or
that the caller is authorized for that source identity.

Compatible strengthening path:

1. **Short term — source allowlist binding.** Add a Worker variable such as
   `ALLOWED_INGESTION_SOURCES` containing canonical source IDs from the
   provider manifests. When configured, POST rejects any bar whose exact source
   is not listed. Keep the existing payload shape and status/source fields.
2. **Medium term — signed provenance envelope.** For provider-produced ingests,
   require a detached signature over a canonical payload containing symbol,
   interval, bars, source, event/retrieval timestamps and a nonce/idempotency
   key. Verify with a per-source public key/`kid`; store `source`, `kid`, and
   `payload_sha256` in new nullable columns via a new migration. Existing rows
   remain valid with null signature fields, and unsigned internal operator
   ingestion can be restricted to explicitly allowlisted internal sources.
3. **Acceptance tests:** unknown source rejected; valid signed payload accepted;
   bad signature rejected; replayed nonce rejected; timestamp-window tampering
   rejected; existing unsigned allowlisted fixtures still pass during migration;
   D1 CHECKs and read-back preserve source and signature metadata.

This proves producer identity/integrity, not market truth. Provider attestation
and licensing remain separate operator decisions.

## 5. Agent runtime truth

Verified registry state:

- 550 profiles, 20 departments.
- Registry valid, no duplicate IDs/memory namespaces.
- Shared core identifier: `shared_central_intelligence`.
- Execution boundary: `profiles_are_templates=true`,
  `independent_models=false`, `llm_inference_enabled=false`,
  `broker_execution=false`.
- Skill catalog: 326 valid entries.

Runtime separation:

| Capability | Truth |
|---|---|
| Registry profiles | 550 templates/specialist profiles. |
| Executable handlers | Bounded research-task dispatch exists; tasks execute through the shared intelligence core, not 550 independent models. |
| Scheduling/execution | SQLite queue, claim/lease fencing, supervisor polling, manual retry lineage and Compose `agent-supervisor` service exist. |
| Shared inference | `intelligence_core.py` can call configured Mercury/FreeLLMAPI-compatible providers, with deterministic offline fallback. Fresh runtime check had no provider execution evidence. |
| Memory isolation | Per-worker memory namespaces and quality/source metadata exist; ownership is enforced at API/middleware boundaries. |
| Evaluation/feedback | Quality evaluation, benchmarks, staging experiments and promotion review modules exist; daily scorecard is currently descriptive counts rather than the full evaluation stack. |
| Autonomous learning | No always-on autonomous learning is proven. Promotion requires operator/reviewer actions; proposals are not durable first-class records. |
| Always-on runtime | Not verified. Fresh DB check: supervisor `not_started`, heartbeat null, 0 assigned/executed/completed/failed/pending tasks. |

Do not claim 550 independent or continuously running AI agents.

## 6. Test and CI reconciliation

### Workflows

- `quality.yml` triggers on pushes to `main`, `feat/**`, `feature/**`, PRs to
  `main`, manual dispatch and weekly schedule.
- `github-pages.yml` is manual for the legacy GitHub Pages frontend.
- `n8n-skill-check.yml` is path-scoped to one skill/workflow.
- Quality jobs: Backend, Frontend, Docker Compose integration, Dependency audit,
  Trivy filesystem, Container image security, Real browser responsive tests,
  Optional Zulip notification.

### Exact CI evidence

- PR #180 `ed2cd5f2`: run `48183495868`, success, 8/8 jobs.
- Phase 5 `906c4c70`: run `48183481298`, success, 8/8 jobs.
- Phase 5 docs commit `5188982a`: run `48187275331`, success, 8/8 jobs.
- PR #180 previous recorded run `48177324032`: success.

### Local evidence on current heads

- Backend (Phase 5): 1,768 tests, 1 skipped.
- Backend (PR #180): 1,734 tests, 1 skipped.
- Worker: PR #180 18 tests; Phase 5 31 tests.
- Frontend classic (PR): 10 Node, 170 UI, 9 Playwright.
- Frontend classic (Phase 5): 17 Node, 170 UI, 18 Playwright.
- 3D: PR 30 tests; Phase 5 40 tests; builds/typecheck/lint passed.
- `pip-audit`: no known vulnerabilities. npm audits: 0.
- Docker Compose config/integration: CI passed.

### Coverage gaps / stale evidence

- No CI job performs real workerd startup; Worker tests use a Node SQLite stub.
  Local workerd evidence exists but is not a CI gate.
- No CI job verifies remote D1 schema/migration/row count or authenticated
  production POST/GET.
- No CI job inspects Vercel environment names/targets or promotes deployments.
- PostgreSQL PRs have their own workflow file but are currently failing/
  conflicting and are not part of the main Quality workflow.
- Older docs cite backend counts such as 1,634/1,708; current reproducible
  counts are 1,768 (Phase 5) and 1,734 (PR #180). Treat older numbers as stale.
- Browser evidence is local/CI Chromium, not deployed production Vercel
  evidence.

## 7. One authoritative roadmap

### P0 — Critical security blockers

1. Replace deployed Worker only after explicit approval; verify unauthenticated
   GET/POST rejection and valid-token read/write.
   - Acceptance: production hostname returns 401 for missing/wrong/malformed
     tokens and 200 only for valid token; no data mutations from unauth tests.
   - Rollback: redeploy prior Worker version ID recorded before change.
2. Inspect Vercel env names/targets through an authorized session; confirm only
   the existing history variables.
   - Acceptance: names/targets recorded without values; duplicates identified.
   - Rollback: restore previous deployment/variables only by approved change.

### P1 — Production integration blockers

3. Verify Cloudflare account and D1 identity read-only; apply migration only
   after approval.
   - Acceptance: account identity, exact UUID, migration history, table/index
     schema and row count recorded.
   - Rollback: additive migration; leave table in place and roll back app code
     unless destructive approval is given.
4. Configure Worker secret and deploy PR implementation after approval.
   - Acceptance: deployed Worker version and binding verified; auth matrix passes.
   - Rollback: redeploy previous Worker version ID.
5. Promote current Vercel build after history URL confirmation.
   - Acceptance: production `/api/research-bars` uses
     `cloudflare-d1-historical-research`, never old backend origin.
   - Rollback: promote previous Vercel deployment ID.

### P2 — Market-data correctness

6. Add source allowlist (implemented as fail-closed `ALLOWED_INGESTION_SOURCES`),
   then signed provenance envelope/idempotency.
   - Acceptance: unknown/bad-signature/replayed payloads rejected; valid signed
     payloads persist with source/kid/hash; legacy rows remain readable.
7. SQLite/D1 multi-source parity is now implemented locally by including
   `source` in D1 identity; remote application still requires approval.
   - Acceptance: cross-store contract tests define winner/source semantics.
8. Keep LIVE/DELAYED behind attestation; keep REST snapshots HISTORICAL; keep
   Hyperliquid missing event-time explicit.

### P3 — 3D terminal integration

9. Promote current 3D build only after Worker/Vercel checks pass.
10. Keep agents/signals/scan fail-closed until a verified source exists.
11. Keep imported snapshot archived; do not promote it.

### P4 — Agent runtime gaps

12. Daily-cycle claiming is fenced and duplicate scheduler polls are idempotent;
    direct manual `run_daily_cycle` calls still append revisions by design.
13. Wire daily consensus to actual findings or keep explicit unavailable state.
14. Make skill-promotion proposals durable or document them as ephemeral audit
    proposals; version reporting is now reconciled.
15. Run supervisor in a controlled environment and record heartbeat/task evidence
    before claiming always-on operation.

### P5 — Operational and external sign-off

16. Add CI gates for workerd startup, Vercel deployment metadata, remote D1
    read-only smoke (with secrets only in CI), and deployed endpoint checks.
17. Refresh stale docs/counts and production evidence after each gate.
18. Obtain explicit owner sign-off for migration, secrets, deployment,
    promotion and production write verification.

### P6 — Optional future features

- Provider lifecycle persistence from PR #139 after schema reconciliation.
- Typed market events from PR #124 after adapting to current contracts.
- PostgreSQL market store from PR #118 after CI/rebase.
- Benchmark governance stack #134→#135 after CI fixes.
- Model-tier routing from PR #123 after rebase and task-runtime review.

## Recommended next milestone

**Milestone: authorized read-only production verification.** Use the existing
Vercel session and Cloudflare authorization to record env names/targets,
account identity, D1 UUID, migration history, schema/indexes and row count.
Then request a separate approval for migration, followed by Worker secret/deploy,
Vercel promotion and authenticated write/read-back. No production-changing step
should be bundled into the first approval.
