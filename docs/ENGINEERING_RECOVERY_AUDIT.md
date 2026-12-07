# Engineering Recovery Audit — Phase 1 (Inventory)

Date: 2026-12-05 02:55 UTC
Mode: research-only engineering recovery
Scope: read-only inventory of the checked-out repository. No source correction
was made before this inventory was complete.

## 1. Repository identity and git state

| Item | Value |
| --- | --- |
| Current branch | `fix/terminal-generated-telemetry-labels` |
| HEAD | `2552b4656587364d6b9755b609c8dfaba69a008f` |
| Supplied starting SHA | `c9a14f12` — **does not exist** locally or remotely |
| Actual intended SHA | `c9c14f1236b62dab2874e57a88b661ddb3401810` — exists locally, not on any remote branch |
| Relationship to `origin/main` | 5 ahead, 0 behind |
| Worktrees | one; `/home/yogeshcoolguy619/MARKET-MIND-AI` |
| Tracked working-tree status | clean |
| Untracked/ignored build output | `frontend/node_modules`, `frontend/dist`, `frontend/playwright-report`, `frontend/test-results`, `.next`, `__pycache__` (all ignored) |
| Local branches | 6, including four unmerged fix branches and `docs/execution-log-readiness` |
| Remote branches | 97 |
| Open PRs | 52 |

The supplied SHA contains a transposition (`c9a14f12` vs the actual `c9c14f12`).
All prior validation referenced the real commit `c9c14f12`; this audit records
the discrepancy rather than pretending the supplied SHA resolved.

### Commits on the current branch after `c9c14f12`

```
d6baed8c docs: record telemetry validation and Binance fix re-verification
a0ff0b68 fix(terminal): label generated telemetry honestly and patch cross-spawn
77b0b228 docs: record terminal integrity gate and PR review
2552b465 docs: review D1 pair and market-structure stacking
```

## 2. Open PR landscape

52 open PRs; 5 are reported `CONFLICTING` (#116, #123, #124, #125, #139), the
rest `MERGEABLE`. Most are drafts. Significant overlapping families:

| Family | PRs | Relationship |
| --- | --- | --- |
| Terminal de-generation | #160, #181, #182 | #181 base is #160's branch; #182 is an alternative full implementation. 13 files overlap between #160 and #181. |
| Market structure / SMC | #163, #174, #176, #177 | #177 contains #163's head but not the local fixture fix `8093aa13`; #176 is a broken duplicate with undefined `BaseModel`; #174 is independent. |
| Cloudflare D1 | #178, #180 | Both base on #177's branch; #180 contains #178; overlap on `researchBars.ts`; neither head contains #177's current tip. |
| Binance public feed | #165, #167 | #167 builds on the normaliser; the local source-label fix `b3a9d8f1` is not pushed. |
| Yahoo interval honesty | #172, #173 | Related provider-contract corrections. |
| Dependabot | #108, #109, #110, #111, #112 | Independent dependency bumps. |

No PR was merged, closed, pushed or force-pushed in this audit.

## 3. Repository shape

| Area | Observed inventory |
| --- | --- |
| Backend | 364 Python files; 140 importable modules under `backend/app`; 205 route decorators. |
| Frontend | Vite/React app in `frontend/`; unit, UI and Playwright suites. |
| 3D terminal | Next.js app in `landing-pages/motion-ai-3d-terminal/`; an additional imported snapshot in `landing-pages/motion-ai-3d-terminal-import/`. |
| Docs | 88 markdown files at `docs/` root plus subdirectories. |
| Compose | 4 services: `backend`, `agent-supervisor`, `frontend`, optional `n8n`; two named volumes. |
| CI | `.github/workflows/quality.yml` (Backend, Frontend, Compose, Dependency audit, Trivy fs/config, container images, browser) plus Pages and n8n workflows. |
| Cloudflare | No worker source or `wrangler` config in this checkout; only docs/PRs and `researchBars.ts` reference the external Worker/D1 bridge. |
| Vercel | `landing-pages/motion-ai-3d-terminal/vercel.json` with security headers and no-store API caching. |

## 4. Duplicate modules and implementations

- `landing-pages/motion-ai-3d-terminal/src/db/schema.ts` and
  `landing-pages/motion-ai-3d-terminal-import/src/db/schema.ts` are two copies of
  the terminal database schema. The imported copy is a snapshot; divergence is a
  future contract risk.
- `backend/app/__init__.py` and `scripts/__pycache__/__init__.cpython-312.pyc`
  produce an expected `__init__.py` basename duplicate, not a real duplicate.
- `route.ts` duplicates are expected Next.js route files across directories.
- Multiple market-data layers coexist: `market_data.py`, `market_quotes.py`,
  `market_data_validation.py`, `four_market_bars.py`, `provider_adapters.py`,
  `provider_policy.py`, `provider_health.py`, `yahoo_finance_adapter.py`,
  `stooq_adapter.py`. On this branch `binance_public_market_data.py` exists only
  on the PR #167 family, not in `main`/current checkout.
- Paper-trading routes exist in `backend/app/paper_trading/` but are registered
  only behind explicit `MM_PAPER_ENABLED` opt-in; default API remains
  research-only.

## 5. Dependencies

### Backend (`backend/requirements.txt`)

`fastapi`, `opentelemetry-api`, `uvicorn`, `pydantic`, `httpx`, `mcp`,
`cryptography`. Direct import counts in `backend/app` + `scripts`: fastapi 7,
pydantic 7, httpx 4, mcp 1, cryptography 1, uvicorn 0, opentelemetry 0.
`uvicorn` is the ASGI entry point and `opentelemetry-api` is required by
FastAPI telemetry; both are used transitively and must not be removed. The
`opentelemetry-api>=1.20,<1.46` constraint from `c9c14f12` is retained.

### Frontend (`frontend/package.json`)

`@xyflow/react` 3 imports, `lightweight-charts` 1, `lucide-react` 5, `react` 17,
`react-dom` 1. All are used.

### 3D terminal (`landing-pages/motion-ai-3d-terminal/package.json`)

`drizzle-orm` 4, `next` 13, `pg` 14, `react` 14 direct imports; `dotenv` 0 and
`react-dom` 0 direct imports (React DOM is used through Next/JSX). `dotenv` is a
candidate for removal but is retained pending confirmation that build tooling
does not consume it.

## 6. Imports, syntax and circular dependencies

- `python -m compileall -q backend/app scripts` → exit 0.
- Import scan of all 140 `backend/app` modules with `PYTHONPATH=backend` →
  0 failures.
- AST import-graph cycle detection over those 140 modules → 0 cycles.
- Frontend and terminal TypeScript checks passed in the previous validation
  cycle; no broken import evidence was found in this read-only inventory.

## 7. Environment configuration

Code reads roughly 60 environment keys. Both `.env.example` files together
document only a subset; notable keys used in code but absent from the examples
include:

- `MARKET_MIND_DB`, `MARKET_MIND_ATTESTED_DATA_SOURCES`, `MARKET_MIND_USER_AUTH`
  related session/cookie flags, `MARKET_MIND_BACKUP_*`, `MARKET_MIND_AUDIT_LOG_*`,
  `MARKET_MIND_DISK_MIN_FREE_MB`, `MARKET_MIND_DR_*`, `MARKET_MIND_RESTORE_TARGET`.
- `AGENT_SUPERVISOR_POLL_SECONDS`, `AGENT_SUPERVISOR_BATCH_SIZE`,
  `AGENT_SUPERVISOR_MAX_CONCURRENCY`.
- `N8N_BASE_URL`, `N8N_API_KEY`, `N8N_REVIEWER_TOKENS_JSON`.
- `ZULIP_SITE_URL`, `ZULIP_BOT_EMAIL`, `ZULIP_API_KEY`.
- `FREELLMAPI_*`, `OLLAMA_*`, `REDIS_URL`, `MM_BACKEND_URL`, `STOOQ_API_KEY`.

Some are intentionally optional or test-only (`FAKE_DB_FIXTURE`,
`FAKE_DOCKER_LOG`, CI variables). The documentation gap is real; no secret
values are present in the examples.

## 8. API and database contracts

- 205 route decorators across backend modules; `/api/ready`, `/api/health`,
  `/api/providers/status`, terminal five/four-market routes and research routes
  are registered on the main app.
- Paper-trading routes are conditionally registered only when
  `MM_PAPER_ENABLED` is truthy; `/api/ready` and `/api/health` report
  `paper_trading: false` and `broker_execution: false` by default.
- SQLite is the default store (`MARKET_MIND_DB`); PostgreSQL schema and Drizzle
  migrations exist in the terminal app; Cloudflare D1 integration is external
  and represented only by stacked PRs.
- Ownership is spread across modules: market observations in `market_store`/
  `four_market_bars`, research results in `research_*`, tasks in worker modules,
  memory in `worker_memory`, audit events in `audit_*`. A single authoritative
  ownership map has not yet been documented.

## 9. Market-data and agent integrity (initial observations)

- Synthetic data is explicitly reserved to source `synthetic-fixture` in
  `market_data.py`/`market_quotes.py`; this is a good boundary, but the terminal
  demo snapshot still generates 550 profiles and generated signals.
- The active 3D terminal labels generated telemetry honestly as of commit
  `a0ff0b68`; `ReactiveCore` still uses generated profiles as visual inputs,
  which is acceptable for a research visualisation but must never be labelled
  as live market observation.
- No verified live provider credentials or D1 connection were found in this
  checkout; no live-data claim is supportable.

## 10. Documentation consistency

- `docs/EXECUTION_LOG.md` and `docs/PRODUCTION_READINESS.md` now describe the
  verified local state; older root-level reports still contain historical
  claims and should be treated as snapshots, not current truth.
- `docs/ARCHITECTURE.md` has not yet been reconciled with the current API and
  terminal contract; this is a Phase 9 task.

## 11. Phase 1 conclusion

The repository is not a blank slate: it has one coherent dependency fix, a
narrow terminal honesty fix, several streams of valuable unmerged work, and a
large amount of dormant/simulated functionality behind explicit flags. The
highest-priority corrections are: (1) keep the dependency constraint and add a
regression gate, (2) resolve duplicate PR families without discarding commits,
(3) enforce one market-data provenance layer, and (4) reconcile documentation
with verified evidence. Phase 2 begins with the authoritative-branch and
dependency-map work; no merge or destructive git operation is authorized.

---

# Phase 2 — Authoritative branch and dependency map

Date: 2026-12-05 02:58 UTC

## Authoritative integration branch

`integration/recovery-2026-12-05` was created from `64e8a141` (the Phase 1 audit
commit on `fix/terminal-generated-telemetry-labels`). It is the single branch
where recovery corrections are accumulated. It contains:

- `c9c14f12` — OpenTelemetry dependency constraint.
- `d6baed8c` — validated execution evidence.
- `a0ff0b68` — terminal generated-telemetry honesty fix and `cross-spawn` patch.
- `77b0b228`, `2552b465`, `64e8a141` — documentation and audit records.

No PR was merged. No commit was discarded, reset, force-pushed or deleted. All
other fix branches remain intact in the repository.

## Duplicate and stacked PR decisions (no git action taken)

| Family | Decision basis | Required action (needs authorization) |
| --- | --- | --- |
| #160 / #181 / #182 | #181 is stacked on #160; #182 is a fuller independent implementation. | Choose #182 as base, cherry-pick #181's unique health-connectivity separation; close superseded PRs only with owner approval. |
| #163 / #176 / #177 / #174 | #177 contains #163 but not `8093aa13`; #176 is broken; #174 is independent. | Land `8093aa13` on #163, mark #176 superseded, decide #163 vs #177 canonical. |
| #178 / #180 | #180 contains #178; both based on a stale #177 tip. | Treat as one stacked pair; rebase/retest together, never merge twice. |
| #165 / #167 | #167 builds on the normaliser; local `b3a9d8f1` fixes provenance label. | Push/cherry-pick `b3a9d8f1` to #167 and re-run Backend. |
| #172 / #173 | Related Yahoo interval honesty corrections. | Review whether #173 supersedes #172. |

## Remaining-task dependency map

| ID | Task | Depends on | Blocks |
| --- | --- | --- | --- |
| R1 | Add OTel `get_logger()` regression test | none | Backend CI confidence, R2 |
| R2 | Re-run full backend suite on authoritative branch | R1 | Acceptance criterion 3 |
| R3 | Enforce market-data provenance fields at one validation boundary | R1 | Acceptance criteria 6–7 |
| R4 | Audit agent telemetry and task lifecycle against real execution | none | Acceptance criterion 11 |
| R5 | Database ownership map for observations/results/tasks/memory/audit | R3, R4 | Acceptance criterion 12 |
| R6 | Compose + `/api/ready` re-verification | R2, R3 | Acceptance criteria 4–5 |
| R7 | Frontend/terminal build, browser and responsive gates | R3 | Acceptance criteria 8–9 |
| R8 | Dependency, Trivy, secret and container security scans | R7 | Acceptance criterion 10 |
| R9 | Reconcile `ARCHITECTURE.md` and readiness docs | R1–R8 | Acceptance criterion 12 |

## Preservation statement

All valuable unmerged work is preserved on its original branches:
`fix/backend-otel-telemetry-compat`, `fix/terminal-generated-telemetry-labels`,
`fix/binance-feed-source-label`, `fix/market-structure-mismatch-test`,
`fix/terminal-fail-closed-cleanup`, `docs/execution-log-readiness`, and the
remote PR branches. No branch was deleted and no history was rewritten.

---

# Step 1 refresh — re-check (2026-12-05 03:42 UTC)

This addendum supersedes the Phase 1 header values above (that section is kept
as the historical record of the first inventory). No source code was changed
for this refresh.

| Item | Current verified value |
| --- | --- |
| Current branch | `integration/recovery-2026-12-05` (no upstream; local-only) |
| HEAD | `22a829d4acfb4f8d3ab98783238feff26b5ceadc` (`fix(terminal): disclose generated agent performance metrics`) |
| Requested start `c9a14f12` | Invalid object name locally (`git cat-file -t` fails) — transposition of the real commit |
| Real commit `c9c14f1236b62dab2874e57a88b661ddb3401810` | Exists locally; contained in **0** remote branches; ancestor of HEAD |
| vs `origin/main` | 0 behind, 10 ahead |
| Working tree at refresh start | 2 modified docs only (`docs/ARCHITECTURE.md`, `docs/EXECUTION_LOG.md`); no untracked files |
| Local branches | 8 |
| Remote-tracking branches | 121 |
| Open PRs (`gh pr list`) | 52 |
| Worktrees | 1 (`/home/yogeshcoolguy619/MARKET-MIND-AI`) |

Commits since `c9c14f12` on this branch: `d6baed8c`, `a0ff0b68`, `77b0b228`,
`2552b465`, `64e8a141`, `10c891fa`, `e323aed0` (OTel `get_logger()` regression
gate), `725452fa` (explicit `provider` provenance field), `22a829d4`
(generated-metric disclosure in terminal panels).

## Environment blocker found and cleared

The home filesystem (`/dev/disk/by-id/google-home-part1`, 4.8G) reached
0 bytes free, which made even `git status` fail writing
`.git/index.lock`. Freed space by deleting only regenerable caches outside
the repository: `~/.cache/pip` and the duplicate Playwright 1254 browser
builds under `~/.cache/ms-playwright/` (1255 retained). Result: 729M free,
85% used. Repo-ignored build output remains the largest home consumer
(`frontend/node_modules` ~210M, terminal `node_modules` ~620M) and is a
standing disk-pressure risk on this host; it was not deleted.

## Re-verification executed in this session (not inherited claims)

Environment: `/tmp/opencode/otel-fixed` venv, Python 3.12.3, fastapi 0.165.1,
starlette 1.10.0, opentelemetry-api 1.45.3, pydantic 2.14.4; DB under `/tmp`.

- `test_opentelemetry_compatibility` → **4/4 OK** (incl. `/api/ready` 200).
- `test_market_quote_contract` + `test_four_market_terminal_api` →
  **19/19 OK** (5 contract + 14 API, incl. `provider == source`,
  `quote_type`/`exchange`/`stale`/`age_seconds` presence, offline board
  never invents a price).

Not re-run in this session (code tree unchanged since their runs; recorded
from `/tmp/opencode` logs with timestamps): full backend suite 1567 run /
0 failures / 0 errors / 1 skipped (`final-full.log`, 2026-12-05 03:23, HEAD
`22a829d4`), terminal verification 51 PASS (`recovery-terminal-verify.log`).
Re-running the unchanged full suite for a documentation-only refresh would
add no evidence (REA CI-audit playbook).

## Outstanding blockers (unchanged)

1. Integration branch is local-only and unmerged; GitHub Actions has not run
   against `22a829d4`. Landing requires explicit authorization (none given;
   none requested here).
2. PR families #160/#181/#182, #163/#176/#177, #178/#180, #165/#167 remain
   unresolved; no PR was merged, closed or pushed.
3. No verified live provider or D1 connection in this checkout.
4. Low `minimatch` advisory remains below the configured audit gate.
5. Home disk pressure (729M free) limits further large installs/builds.

---

# Master Directive re-issue — Step 1 fresh inventory (2026-12-05 03:54 UTC)

Read-only inspection from current state. No files were modified during the
inspection (working tree verified clean before and after); this addendum is
the Step 1 deliverable. Steps 2–9 were **not** started or re-executed in
this pass. Prior-cycle evidence remains recorded in `docs/EXECUTION_LOG.md`
and `/tmp/opencode/*.log`; it is referenced below only where re-verified
counts changed.

## Git state

| Item | Value |
| --- | --- |
| Branch | `integration/recovery-2026-12-05` (no upstream, local-only) |
| HEAD | `d65fef76f22d6a785f6b4034bbb200cb6fdc6f98` |
| vs `origin/main` | 0 behind, 16 ahead |
| Working tree | clean (0 modified/untracked) |
| Local branches | 8 |
| Remote-tracking branches | 121 |
| Tracked files | 1316 |
| Worktrees | 1 |
| Requested `c9a14f12` | **Unavailable** — invalid locally (`git cat-file` fails) and on GitHub (`gh api …/commits/c9a14f12` → 422 "No commit found") |
| Real `c9c14f1236b62dab2874e57a88b661ddb3401810` | Exists locally as HEAD ancestor; also **absent on GitHub** (422) and contained in 0 remote branches (`git branch -r --contains`) |

Preservation decision stands: the requested commit cannot be preserved
because it does not exist; the actual intended commit `c9c14f12` is preserved
as an ancestor of the integration branch. No history was rewritten.

## Pull requests

52 open (43 drafts, 47 MERGEABLE, 5 CONFLICTING) via `gh pr list`.
Families and stacking decisions: see Phase 1 §2 / Phase 2 map above. No PR
was merged, closed, pushed or commented on in this inspection.

## Architecture inventory

| Area | Observed |
| --- | --- |
| Backend | 357 tracked Python files under `backend/`; 140 modules under `backend/app/`; 205 route decorators (`@(app\|router).(get\|post\|put\|patch\|delete)`) |
| Frontend (`frontend/`) | Vite/React; scripts: `dev`, `build` (tsc + build.mjs), `test` (node --test), `test:ui` (vitest), `typecheck:test`, `test:e2e` (build + playwright) |
| 3D terminal | Next.js in `landing-pages/motion-ai-3d-terminal/` (66 tracked `src/` files); scripts: `dev/build/start/lint/typecheck` |
| Imported snapshot | `landing-pages/motion-ai-3d-terminal-import/` (53 tracked `src/` files), archived copy audited separately in CI |
| Compose | `docker compose config --services` → `backend`, `agent-supervisor`, `frontend` (n8n is profile-optional, not in default listing) |
| CI | 3 workflows: `quality.yml`, `github-pages.yml`, `n8n-skill-check.yml` |
| Toolchain (host) | Python 3.12.3, Node v26.14.0, npm 12.2.3, Docker 29.10.1 |

## Duplicates

- Basename scan of 1316 tracked files: 1076 unique basenames, 69 duplicated
  basenames — dominated by expected repeats (`SKILL.md` ×117 vendored skills,
  `README.md` ×17, Next.js `route.ts` ×17, fixture `example_signal_engine.py` ×16).
- `src/db/schema.ts` pair: still byte-identical (SHA-256 `649937d70a18…`);
  since `b45854af` the terminal verification gate fails if they diverge.
  The surrounding `src/` trees differ in 38 entries (import is an older
  archived snapshot); the schema pair is the only identical-and-load-bearing
  duplicate.
- Backend dependency duplicate guardrails: `requirements.txt` (with the
  `opentelemetry-api>=1.20,<1.46` constraint), `requirements-stable.txt`
  (verified snapshot), `requirements-pynecore.txt`.

## Database ownership (verified refs)

- SQLite default: `MARKET_MIND_DB` referenced in 19 backend modules;
  ownership split across `market_store.py`/`four_market_bars.py` (observations),
  `research_*` (results), `worker_registry.py`/`worker_runtime.py` (tasks/leases),
  `worker_memory.py` (memory), `audit_*` (audit events) — see
  `docs/ARCHITECTURE.md` §7 table.
- Terminal PostgreSQL/Drizzle: 1 migration directory
  (`drizzle/20261127034429_initial_schema`) under the active terminal app.
- Cloudflare D1: external only; no worker/wrangler source in this checkout.

## External provider integrations (code present in this checkout)

Market/provider modules under `backend/app/`: `market_data.py`,
`market_quotes.py` (canonical `MarketQuote` boundary), `market_store.py`,
`market_data_validation.py`, `four_market_bars.py`, `four_market_terminal.py`,
`provider_adapters.py`, `provider_policy.py`, `provider_health.py`,
`yahoo_finance_adapter.py`, `stooq_adapter.py`, plus market breadth/events/
discovery/diagnostics modules. No `binance*.py`/`alltick*.py` module is in
this tree (that work sits on unmerged PR branches). No provider credentials
were present or read in this inspection; no live-data claim is supportable.

## Test configuration

- Backend: 212 tracked files in `backend/tests/test_*.py`; CI-style runner is
  stdlib `unittest discover` with `PYTHONPATH=backend` (see prior logs;
  full-suite re-execution belongs to Step 3, not this inspection).
- Frontend: `node --test` unit + Vitest UI + Playwright e2e (see scripts above).
- Terminal: `verify-terminal.mjs` / `verify-unreachable-db.mjs` HTTP gates
  plus typecheck/lint/build; no unit-test runner in its `package.json`.

## Step 1 conclusion

Repository identity, duplicates, architecture, DB ownership, providers and
CI/test configuration are recorded above from fresh counts. The requested
starting commit `c9a14f12` is unavailable locally and remotely; work
continues from its real counterpart `c9c14f12` as preserved on
`integration/recovery-2026-12-05`. Next per directive: Step 2
(get_logger() CI/dependency reproduction) — not started in this pass.

---

## Step 4 — market-data integrity field audit (2026-12-05 10:06 UTC)

Baseline: `integration/recovery-2026-12-05`, code commit `bad2619b`.
The terminal PR #182 head `45aa8ce7` is not contained in this branch; it was
used only as a comparison reference and no git history was rewritten.

### Current provenance boundaries

`MarketQuote` is the canonical quote boundary. Every payload carries `source`
and `provider` aliases, event `timestamp`, `retrieved_at`, `status`,
`status_label`, `quote_type`, `stale`, `age_seconds`, `max_age_seconds` and
derived `timestamp_exchange_local`. Operator attestation is required for
`LIVE`/`DELAYED`; `SYNTHETIC` requires a source; `UNAVAILABLE` requires a
reason and carries no bid/ask. Those rules remain unchanged.

The audit closed three confirmed gaps:

1. The reserved `synthetic-fixture` source could be promoted to LIVE/DELAYED
   by an attested list containing that reserved name, and could be represented
   as HISTORICAL in `MarketQuote`. It is now checked before attestation, at
   the quote model and at the batch model.
2. Quote timestamps are now normalized to UTC as documented; exchange-local
   wall time remains a separate derived field.
3. OHLCV responses now derive `status_label` from the validated batch and
   expose a `provider` alias. `interval_support()` and `ingest_bars()` reject
   commodities explicitly, because that adapter supplies only quote snapshots.

### Evidence

- Targeted regressions across 18 modules: **190 tests OK**.
- Full CI-style backend suite with exact-version dependencies: **1,575 run,
  0 failures, 0 errors, 1 skipped, OK**.
- `compileall` on `backend/app`, `backend/tests` and `scripts`: exit 0.
- Raw logs: `/tmp/opencode/step4-targeted.log`, `/tmp/opencode/step4-full.log`.
- No live provider, broker connection, fabricated price or test weakening was
  introduced. PR merges and deployment remain out of scope.

---

## Agent execution and persistent memory boundaries (2026-12-05 10:26 UTC)

The current integration tree was inspected read-only; HEAD remained `4099f72a`.

- **Execution:** `analytical_agent_tasks.py` persists queued/running/completed
  research tasks in SQLite with `execution_attempts` and `execution_token`.
  Duplicate dispatch loses the CAS claim, and stale executors cannot finalize
  a newer attempt or write quality/learning side effects. One supervisor lease
  row enforces single-host leadership; `test_supervisor_two_process_race`
  verifies two-process contention.
- **Memory:** `worker_memory.py` is an append-only table of evidence notes for
  registered worker templates. Types, JSON finiteness, content size, source
  refs and quality labels are bounded. `recall_memory` is lexical keyword
  overlap over at most 500 scoped notes, not semantic search or instruction
  execution. Learning candidates and improvement proposals require explicit
  review records and never mutate the original note.
- **Ownership:** `resource_ownership` is durable; unclaimed and cross-user
  memory references are denied by default (`test_worker_memory_ownership`).
- **Boundary:** one shared intelligence core (`intelligence_core.py`), not 550
  autonomous models. Task results use `shared_core_synthesis` or
  `provider_unavailable_or_not_configured`; the terminal labels generated
  profiles/signals as generated/demo. Runtime reports `broker_execution:
  false`; no wallet key, signing path, order router or live-fetch claim exists.
- **Validation:** 106 targeted tests OK; full suite, frontend, browser,
  terminal, security and Compose gates were re-run after the Step 4 commit and
  are recorded in `docs/EXECUTION_LOG.md`. No code change resulted from this
  boundary audit.

---

## Terminal PR and Cloudflare D1 disposition (2026-12-05 10:28 UTC)

- PR #182 head `45aa8ce7dd12e750728fbeb3df26a04bb1bebef7` is the only one of
  #160/#181/#182 with a complete green GitHub Actions run (`47380037574`).
  It is the canonical fail-closed terminal implementation for any future owner
  decision. PR #160's exact head has the reproduced `get_logger()` failure;
  PR #181 is a draft stacked on #160 with no CI on its head.
- Overlap counts: #160∩#181 13 files, #160∩#182 13 files, #181∩#182 21 files.
  #181-only files are `src/app/api/health/route.ts`,
  `src/components/panels/CoreTelemetry.tsx`, `src/lib/agents.ts`; #182-only
  files are `scripts/verify-unreachable-db.mjs`,
  `src/app/api/five-market/route.ts`, `src/lib/market.ts`. No merge/rebase was
  performed; the safe plan is recorded in `docs/EXECUTION_LOG.md`.
- Cloudflare D1 is external-only in this checkout: no Worker or `wrangler`
  source is tracked. PRs #178/#180 document zero rows in
  `research_ohlcv_bars`, an absent Worker `API_TOKEN`, approved-host gating,
  GET reads, explicit POST ingestion and fail-closed empty reads. Real auth,
  ingestion and non-zero row verification require authorized operator action;
  no local evidence supports a production D1 claim.

Isolated execution of PR #180's contract tests (10:44 UTC): the committed test
fails on Node 26 with `ERR_MODULE_NOT_FOUND` because its import omits `.ts`;
a scratch copy with only that import corrected passes **8/8**. This is a
PR-branch test-wiring defect, not an integration-branch change, and the
Cloudflare gate remains BLOCKED.
