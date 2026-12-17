# Repository Remediation Report — MARKET-MIND-AI

Living audit/remediation trail. **Progress categories used:** Not inspected ·
Inspected · Issue confirmed · Fix implemented · Tests passed · PR opened ·
Merged and verified. No completion percentages are claimed; status is per-item.

## 1. Starting state (Phase 0, 2026-12-12)

- Repository: `https://github.com/djny45/-MARKET-MIND-AI`, local checkout
  `/home/yogeshcoolguy619/MARKET-MIND-AI`.
- Branch found checked out: `docs/record-benchmark-store-boundary` @
  `ed96f3f02f4333c57cf378ca61145969869d911b`, **clean working tree** (no staged,
  unstaged or untracked tracked changes; only ignored `data/`,
  `frontend/playwright-report/`, `frontend/test-results/`,
  `landing-pages/motion-ai-3d-terminal/tsconfig.tsbuildinfo`).
- That HEAD is an ancestor of `origin/main`, **121 commits behind**. All audit
  and fix work was therefore based on `origin/main` =
  `6afaaa203b438b5fecaead8e61c8d73e53a69d19` in isolated worktrees; the found
  checkout/branch was not modified, reset, force-pushed or deleted.
- Open PRs at audit start: **22**. The two known cleanup PRs were verified
  current, not assumed:
  - PR #188 (draft, MERGEABLE, head `c12bc8e7499d6d567d88063d8ef196d1b7153880`):
    removes two byte-identical UAT screenshots + qualifies the report.
    **Inspected — left untouched (no overlapping edits made).**
  - PR #189 (draft, MERGEABLE, head `e2d4ba5ed3a08092bdeb0e7bb46be1b9f12c4b05`):
    removes a duplicate standalone `import json` from `backend/app/main.py`.
    **Inspected — left untouched.**
- No PRs were merged and no deployment settings were changed.

## 2. Scope of inspection (Phase 1)

- `origin/main` tree: **1,360 tracked files** (16.3 MB), 446 `.py`, 583 `.md`
  (incl. `.agents/`), 132 `.ts/.tsx` app sources, 156 files under
  `landing-pages/`, 393 under `backend/`, 72 under `frontend/`.
- Method: `git ls-tree -r` enumeration + blob-hash duplicate analysis; AST
  route/import inventory for all backend Python (0 parse errors); full reads
  of entrypoints, provider adapters, readiness/health, Docker/CI config;
  three delegated area audits (backend, frontend/terminal/infra,
  tests/security/docs) whose load-bearing findings were re-verified directly
  before any fix was implemented.
- **Files skipped: none entirely skipped.** Binary assets (37 PNG, JPG, ZIP,
  woff2) were classified by hash/size/reference, not pixel-inspected. The
  423-file vendored `.agents/skills/vibe-trading/` import was inventoried by
  path/hash and sampled, not line-read file-by-file. Everything else was
  inspected at least at AST/grep/structure level; security-sensitive paths
  (auth, providers, readiness, terminal proxies) were read in full context.

## 3. Architecture map (verified, not README-derived)

- **Backend (active):** FastAPI app in `backend/app/main.py` (3,795 lines) —
  190 of 220 AST route decorators inline; 4 extracted prefix-less routers
  (`agent_council_api.py`, `integration_status.py`, `skill_routes.py`,
  `terminal_routes.py`, `include_router` at `main.py:188,1181-1191`). ~142
  single-topic service modules; shared SQLite (`MARKET_MIND_DB`) via
  `sqlite_tuning.py` (WAL + busy timeout); 35 tables via per-module
  `CREATE TABLE IF NOT EXISTS` — no Alembic; only `market_store.py` is
  versioned (v1). 12 modules are test-only (never wired into the app).
- **“550 agents” (verified reality):** 550 generated **template profiles**
  (`workers.py:44-94`, hard-coded `"model": "shared_central_intelligence"`,
  `"status": "template"`, `independently_measured: False`) over **one shared
  LLM provider** (`intelligence_core.synthesize_research`). The codebase
  states this honestly (`worker_registry.py`:
  `profiles_are_templates=True, independent_models=False,
  llm_inference_enabled=False`). Six supervisory roles (SCOUT, TRADER, RISK,
  CRITIC, EVOLVER, VALIDATOR) are prompt/context roles, not independent
  processes. Queued tasks need the separate supervisor process/CLI, which
  lifespan does not start. **Not 550 autonomous agents.**
- **Market data:** Binance public klines/backup + WS `aggTrade` normalizer;
  Yahoo chart adapter (native 15m/1h/1d only, 4h explicitly rejected — never
  relabelled); ECB/Frankfurter 1d-only fixings; CoinGecko OHLC (see P1-1).
  Provenance discipline is strong: attestation downgrades unattested
  LIVE/DELAYED → HISTORICAL, failures return UNAVAILABLE (never zeroes),
  validators reject non-finite/OHLC-violating/naive/duplicate/future bars.
- **Frontend (active):** Vite/esbuild React SPA (`frontend/`, **not** Next.js),
  fail-closed pricing in `FourMarketTerminal.tsx` (null/non-finite → `—`,
  unattested source strip). Same-origin Docker path fine; GitHub Pages
  cross-origin path breaks CSRF cookie readability (fail-closed, P2).
- **3D terminal (active):** `landing-pages/motion-ai-3d-terminal/` (93 files,
  Next.js, own `vercel.json`); fail-closed core (`engine.ts` returns empty
  `provider-unavailable` snapshot). **Import snapshot preserved:**
  `landing-pages/motion-ai-3d-terminal-import/` (63 files) is referenced by
  CI (`quality.yml:427-471`) and by `verify-terminal.mjs:23` schema-parity
  check — **deliberately not deleted** (see §5).
- **Infra/CI:** `docker-compose.yml` (backend `expose`-only, frontend/n8n
  loopback, `cap_drop: ALL`, non-root), `quality.yml` jobs = backend,
  frontend, container-smoke, dependency-audit, trivy, container-security,
  browser, zulip-notify. Dependency-audit job currently mutates the PR branch
  (P2, not fixed here).

## 4. Confirmed duplicate groups (Phase 3, exact blob hashes)

1,360 blobs → 1,322 unique; **38 duplicate groups (76 files)**:

| Group | Classification | Action |
|---|---|---|
| `docs/uat-evidence/{agent-network,overview}-after-fix.png` = canonical PNGs | SAFE TO REMOVE | **Already PR #188 — untouched here** |
| 34 files identical between `landing-pages/motion-ai-3d-terminal/` and `…-import/` (shaders, configs, `Scene.tsx`, fonts…) | REQUIRED SNAPSHOT (for now) | **Preserved** — CI + `verify-terminal.mjs` depend on the import tree; migrate parity fixture first (§6 P2-5) |
| `.agents/skills/vibe-trading/{LICENSE,NOTICE}` = `docs/upstream-intelligence/vibe-trading/{LICENSE,NOTICE}` | REQUIRED LICENSE/NOTICE | **Preserved** in both upstream contexts |

Semantic duplicates confirmed (not deleted — need deliberate design work):
two correlation implementations, two shadow trackers, duplicated
`n8n_workflow_drafts` DDL ×2, `_get_json` ×5, `_connect` ×17, three parallel
market-ingestion stacks, ~15 competing FINAL/READINESS docs, 6 overlapping
security docs, `.claude` vs `.agents` n8n skill mirror.

## 5. Files deliberately preserved

- `landing-pages/motion-ai-3d-terminal-import/` — snapshot with a fabricated
  demo engine (`engine.ts` random-walk, footer “simulated market data ·
  550 agents”); nothing deploys it today, but `verify-terminal.mjs` + CI
  depend on its `src/db/schema.ts`. Deletion blocked on extracting a parity
  fixture (P2-5 below). **Do not deploy it via a Vercel root-dir mistake.**
- LICENSE/NOTICE duplicate copies (above); all UAT evidence except PR #188's
  two files; `artifacts/motion-ai-3d-terminal (3).zip` (563 KB, inventoried,
  not removed — no reference search justified deletion);
  `docs/upstream-intelligence/` vendored import (labelled reference data).

## 6. Prioritized findings (Phase 6) and disposition

### P0 (conditional — not fixed, needs operator decision)
- **Auth fail-open by default:** `API_AUTH_REQUIRED`/`MARKET_MIND_USER_AUTH`
  default false (`api_auth.py:23`, `user_session_middleware.py:139-164`,
  `authorization.py:376-385`, `docker-compose.yml:17-22`); strict mode only
  via `APP_ENV=production`/`ENV_VALIDATION_STRICT`. Safe in shipped Compose
  (loopback-only), critical if exposed. **Status: Issue confirmed.**
  Flipping defaults is a deployment decision, not made unilaterally here.

### P1
1. **CoinGecko interval relabelling** (`four_market_bars.py:59,220-259`):
   day-window→interval mapping with no spacing verification; hourly candles
   were accepted as `1d` (existing tests encoded this). **Status: Fix
   implemented + Tests passed + PR opened (#190).**
2. **Classic terminal fabricated prices**:
   `frontend/public/{market-terminal,terminal}.html` hardcoded $68,242.12
   etc. + `Math.random()` live-looking updates, linked from `App.tsx:389`.
   **Status: Fix implemented + Tests passed + PR opened (#192).**
3. **15 backend tests silently never run in CI** (pytest-style functions in
   4 files; CI uses unittest discovery). **Status: Fix implemented + Tests
   passed (full suite) + PR opened (#191).**
4. **3D terminal unauthenticated token-bearing proxies**
   (`research-bars/route.ts:15` accepts `?refresh=true` from anyone →
   server-side POST ingestion with injected `MARKET_MIND_API_TOKEN`;
   same pattern in five-market/skills/research routes). **Status: Issue
   confirmed — not fixed** (needs an operator-secret/auth design decision;
   documented for follow-up PR).
5. **Unauthenticated-when-auth-off compute surface** incl. LLM-probing
   `/api/intelligence-core/health` (`main.py:2476`). **Status: Issue
   confirmed** (subsumed by P0 decision).

### P2
- **`/api/ready` claimed `paper_trading_simulated: True`** while lifespan
  never initialises the paper engine (`main.py:1092` vs `:141-144`).
  **Status: Fix implemented + Tests passed + PR opened (#193).**
- **Frontend Docker non-reproducible** (`npm install`, no lockfile) +
  production sourcemaps shipped. **Status: Fix implemented + Docker build
  verified + PR opened (#194).**
- **Yahoo chart-error validation unreachable** (dead code after limiter
  return, `yahoo_finance_adapter.py:142-149`). **Status: Fix implemented +
  Tests passed + PR opened (#190, bundled with P1-1 as provider integrity).**
- Not fixed (documented): CI dependency-audit mutates PR branches
  (`quality.yml:463-495`, `contents: write`); import-snapshot coupling
  (`verify-terminal.mjs:18-36`); ~23/28 `scripts/` never run in CI incl.
  backup/DR orchestrators; `scripts/host/*` hardcodes `/home/jovyan/...`;
  Pages cross-origin CSRF dysfunction; TLS template not tied to env
  hardening; unversioned SQLite schema across 17 modules; session survives
  removal of all users (`user_auth.py:149-160`); wildcard-CORS possible in
  non-strict mode (`env_validation.py:112-114,172-176`); SSRF redirect
  following in fixed-host adapters; landing-page `npm test` never run in CI.

### P3/P4 (documented, not fixed)
`main.py` god-module (3,795 lines, mid-file router includes); stacked-alias
duplicate OpenAPI operation IDs (`terminal_routes.py:39-41,91-93`); Yahoo 4h
→ 502 vs 400 inconsistency; `App.tsx` `any` sprawl; stale 3D deployment
docs; duplicated doc trees (583 `.md`); no coverage gate anywhere;
timing-sensitive supervisor tests; `marketMindAdapter.ts` stale
`dataOrigin:"local-simulation"` label.

## 7. Tests executed — actual outcomes (Phase 8)

| Command (branch) | Outcome |
|---|---|
| AST parse all `backend/**/*.py` (origin/main) | 0 syntax errors |
| `PYTHONPATH=backend` unittest: `test_four_market_bars` + `test_yahoo_finance_adapter` (#190) | **36 tests OK** |
| CI-style discovery over 4 converted files (#191) | **15 collected, 15 OK** (was 0 collected) |
| **Full backend suite** `unittest.defaultTestLoader.discover("backend/tests")`, `PYTHONPATH=backend` (#191 branch = origin/main + conversions) | **1,749 run, 0 failures, 0 errors, 1 skipped — OK** (359.9s) |
| Full backend run **without** PYTHONPATH (initial attempt, invalid) | 1,155 collected, 90 import errors `No module named 'app'` — environmental, superseded by the run above |
| `npm ci && npm run build` (#192) | OK; `dist/` contains neither classic page |
| `npm run test:ui` (#192) | **170/170 pass** |
| `npm test` node suite (#192) | **10/10 pass** |
| New `test_readiness_execution_boundary` (#193) | **1 test OK** |
| `docker build -t market-mind-frontend-audit frontend` (#194) | **Succeeds**; image has no `*.map` files |
| Full backend suite on #190/#193 branches; Playwright e2e; backend image build | **Not run locally** — rely on PR CI checks (stated per-PR) |

## 8. PRs opened by this audit (all draft, none merged)

| PR | Head SHA | Change |
|---|---|---|
| #190 | `b3c3082c38281b5789cc24d672baddcf64ec5b52` | CoinGecko spacing verification + Yahoo chart-error fix + tests |
| #191 | `596adba1d6ad84872c28c93df8f67b829f45c677` | Collect 15 skipped tests under unittest |
| #192 | `04d054a8abfbcd3de5f96622bb57fdea779c573b` | Remove classic fabricated terminal; health fail-closed |
| #193 | `7de78a72f46d3443f5fe357f7f98f36abd90b2c8` | Readiness paper-simulation honesty + test |
| #194 | `e71893b14ec525f29e78667cef1cc9bba7128a02` | Docker `npm ci` + no prod sourcemaps |
| (this report) | see PR | Living audit trail |

Pre-existing #188 (`c12bc8e7…`) and #189 (`e2d4ba5e…`) verified and untouched.
Overlap notes: #190 touches files also in conflicting draft #159 (land #190
first or rebase #159 over it); #192/#194 both touch `frontend/scripts/build.mjs`
at different lines; #193 touches `main.py` at different lines from #189.

## 9. Remaining work / blockers

1. **Operator decisions needed:** auth-on-by-default posture (P0/P1-5);
   gating 3D-terminal token proxies (P1-4); CI dependency-audit made
   read-only.
2. **Snapshot migration:** extract `db/schema.ts` parity fixture out of
   `motion-ai-3d-terminal-import`, then retire the import tree deliberately
   with CI/build verification (never delete it first).
3. **Provider follow-ups:** Yahoo 4h error-contract alignment (400 vs 502);
   redirect-hardening for fixed-host adapters (SSRF consistency).
4. **Maintainability:** versioned migrations beyond `market_store`;
   split `main.py`; deduplicate correlation/shadow/DDL clusters; wire or
   label the 23 unexecuted scripts; consolidate FINAL/READINESS/security
   doc trees under `docs/CURRENT-IMPLEMENTATION-STATUS.md` (itself stale vs
   `6afaaa20`).
5. **Verification gaps:** no coverage gate; Playwright bypasses nginx stack;
   landing-page test suite not in CI.

## 10. Evidence rule

Every “fixed/passed” claim above names the exact command and result from
this session. Anything not listed in §7 was **not** run locally and must be
confirmed by PR CI before merge. Nothing was merged or deployed.

## 11. Phase 5 update (2026-12-12, later session)

Recovery re-verified before any Phase 5 change: local checkout unchanged
(`docs/record-benchmark-store-boundary` @ `ed96f3f0`, clean), `origin/main`
unchanged at `6afaaa20`, and **PRs #188–#195 all OPEN, draft, MERGEABLE with
every CI check SUCCESS** (Backend, Frontend, Docker Compose integration,
Dependency audit, Trivy filesystem scan, Container image scan, Real browser
responsive tests, Zulip notify). This report still exists only on PR #195's
branch. Statuses below use NOT STARTED / INVESTIGATING / IMPLEMENTED /
TESTED / PR OPEN / MERGED / VERIFIED. **Nothing has been merged or deployed;
no PR below is MERGED or VERIFIED.**

| # | Work item | Status | Evidence |
|---|---|---|---|
| 196 | Auth sessions fail closed when user removed (incl. last admin); credentialed-CORS wildcard dropped (`cors_origins`); strict mode requires valid users + an admin; Compose explicit `APP_ENV=development` | IMPLEMENTED / TESTED / PR OPEN | 37 auth/env tests OK; `docker compose config -q` valid. Auth-on-by-default for exposed deployments remains an operator decision (P0 posture unchanged deliberately: local defaults preserved, production strict gate applies when `APP_ENV=production`) |
| 197 | 3D-terminal `refresh=true` ingestion gated by server-side operator token (`x-terminal-operator-token`); 403 fail-closed; read-only paths unchanged | IMPLEMENTED / TESTED / PR OPEN | `npm test` 8/8; build+tsc+eslint pass; live server: refresh=true → 403, refresh=false → 200 |
| 198 | Yahoo `4h` rejected as 400 before provider call (was 502 after adapter rejection) | IMPLEMENTED / TESTED / PR OPEN | 36 provider/API tests OK |
| 199 | CI dependency-audit read-only (`contents: read`); commit/push/re-dispatch step removed; replaced by fail-on-drift check; artifacts preserved | IMPLEMENTED / PR OPEN (CI proof pending on the PR itself) | Local regen drift = none on `6afaaa20`; YAML parses; no write/push/dispatch refs remain |
| 200 | Versioned baseline adoption for `market_store` (`db_migrations.ensure_baseline`): legacy DB backed up before first write, repeat = no-op, too-new refused | IMPLEMENTED / TESTED / PR OPEN | 5 new + existing store tests = 12 OK. Other modules' tables still unversioned (follow-up) |
| 201 | Schema parity fixture extracted (`scripts/fixtures/imported-schema.ts`); verifier no longer reads import tree. Snapshot **not** deleted (steps 2–3 follow separately) | IMPLEMENTED / TESTED / PR OPEN | Build OK; `verify-terminal.mjs` 26/26 PASS incl. parity |
| 202 | Single canonical n8n drafts/reviews/imports DDL (`n8n_workflow_schema.py`) | IMPLEMENTED / TESTED / PR OPEN | 42 n8n tests OK; exactly one drafts DDL remains |
| 203 | Extract `/api/health` + `/api/ready` → `operational_routes.py` (behavior verbatim; PR #193 rebases its fix onto it) | IMPLEMENTED / TESTED / PR OPEN | 27 tests OK (1 pre-existing skip); OpenAPI operation IDs unchanged |

### 550-agent runtime — gate status (per `docs/550-AGENT-RUNTIME-GAP-AUDIT.md`)
Implemented: registry/templates, shared-inference topology honestly labelled,
durable queue + supervisor (`run_supervisor`, Compose `agent-supervisor`),
worker-scoped memory, evidence/benchmark records, human-reviewed learning
proposals. Partial: per-agent context isolation (namespaces exist; ownership
enforcement on worker routes is selective — P2 from Phase 1 audit). Not
started: independent model instances or measured isolation claims, evaluated
learning loop with regression gates, capacity-proven concurrent execution.
**No capability has been expanded or re-claimed in Phase 5; research-only
boundary unchanged.**

### Script classification (`scripts/`, 28 top-level files)
- **CI-validated:** `deploy_check.sh`, `load_check.py`,
  `check_harness_adapters.py`, `ci_zulip_notify.py`, `check_doc_links.py`
  (via `test_doc_links` in the backend suite).
- **Manual read-only/validation:** `config_preflight.py`,
  `private_mode_check.py`, `ingress_gate_check.py`, `external_evidence.py`,
  `host_recovery_plan.py`, `recovery_report.py`, `validate_four_market_*.py`.
- **Manual, write/destructive-capable (never run against production
  casually):** `backup_orchestrator.py`, `restore_orchestrator.py`,
  `backup_scheduler.py`, `s3_offhost.py`, `dr_common.py` + `backup_crypto.py`
  + `cloud_config.py` (libraries), `docker_volume_drill.py`,
  `migration_rollback.py`, `service_restart_recovery.py`,
  `install_schedule.py`, `live_market_feed.py` (writes the market store).
- **Manual integration utilities:** `jupyter_dashboard_bridge.py`,
  `setup_camofox_browser.sh`.
- `scripts/host/*` remains host-specific (`/home/jovyan/...` paths, external
  bootstrap) — INVESTIGATING; portable-env parameterization is follow-up.

### Remaining Phase 5 blockers (explicit)
1. Merge-order decisions (human): #188–#203 are independent drafts off
   `6afaaa20`; suggested order #201 → #199 → snapshot-deletion PR, #203 →
   #193 rebase, #190 before #159.
2. Operator decisions: auth-on-by-default exposure posture; operator-token
   provisioning for terminal refresh (PR #197 fail-closed until set).
3. Follow-ups not started: snapshot deletion (step 3, after #199/#201 land);
   versioned migrations for the other ~16 table-owning modules; further
   `main.py` extractions (market-data, agents, auth domains); remaining
   duplicate clusters (correlation, shadow, `_get_json`/`_connect`, three
   ingestion stacks); coverage gates; SSRF redirect hardening on fixed-host
   adapters; Commodities (silver/crude) provider coverage remains
   quote-snapshot-only where unimplemented — never fabricated.

## 12. Final status snapshot (2026-12-12,compact)

`origin/main` still `6afaaa20`. **No PR below is merged; nothing deployed.**
All are OPEN/draft/MERGEABLE at snapshot time. Full per-PR titles/SHAs in
the session final status (`/tmp/MARKET_MIND_FINAL_STATUS.md`, local only).

- **CI fully SUCCESS (9 checks):** #188, #189, #190, #191, #192, #193, #194,
  #195, #196, #197, #198, #199, #201, #202.
- **#200:** Backend initially **FAILED** — `test_sqlite_tuning` factory guard
  flagged raw `sqlite3.connect` in new `db_migrations.py` (1,739 tests ran,
  1 failure). Fixed by routing the backup destination through
  `sqlite_tuning.connect` (local: 19 tests OK), pushed as `6795d768`;
  **rerun subsequently ALL SUCCESS** (verified 2026-12-12 later pass).
- **#203:** Backend initially pending, then **FAILED** — existing
  `test_service_status` imports `readiness` from `app.main` (missed by the
  extraction's targeted local runs). Fixed on the same branch by pointing
  the import at `app.operational_routes` (local: 46 tests OK), pushed as
  `9b5c264d`; CI rerun pending at final snapshot.
- **#199 update:** snapshot retirement **step 2** added on the same branch
  (`bf5779d6`) — import-snapshot audit step, its diagnostics/artifact
  entries, and its lockfile drift path removed; job stays read-only.
  Step 3 (deleting the import tree) waits until #199 + #201 land.
- **#204** (this report, stacked on #195): no quality checks — expected:
  `quality.yml` triggers `pull_request` only for base `main`, and #204's
  base is `docs/repository-remediation-report`. Checks apply once #195
  lands and #204 is retargeted; not a failure.

### Later-pass corrections (same day, existing branches only — no new PRs)
- **#203 verified green at `9b5c264d`** (Backend rerun PASS; the commit
  `8bb0264d` named in the continuation brief does not exist in the fetched
  repo — actual head above). Then market-data extraction slice added on the
  same branch (`f48aad32`: validate/overview/lineage → `market_data_routes.py`,
  32 local tests OK).
- **#201 consolidated + step 3 done:** PR #199's branch merged into #201
  (`5ad87845`), then `landing-pages/motion-ai-3d-terminal-import/` deleted
  (`a4876c24`, `203c07d3`) after verifying zero functional references;
  terminal build + 26/26 provenance checks pass with the tree absent.
  Merging #199 separately afterwards is a no-op.
- **#190 SSRF hardening** (`b81ba35e`): all fixed-host provider transports
  (provider_adapters incl. authenticated commodities, four_market
  CoinGecko/ECB, Yahoo) now use a no-redirect opener; loopback-302
  regression test; 111 provider tests OK.
- **#200 extended** (`15e026c7`): `worker_memory` adopted into baseline
  adoption on the shared DB file; 41+12 local tests OK.
- **#180 re-verified:** OPEN, non-draft, MERGEABLE, all checks SUCCESS at
  `ddbbe1d6`. Overlaps to sequence: `quality.yml` with #199, terminal
  research-bars route/lib with #197 — whichever lands second rebases.

### Exact next three engineering tasks (priority order)
1. Land the green, independent stack in safe order and rebase dependents:
   #191/#188/#189 cleanups, #190 (before #159), #201 → #199, #203 → #193
   rebase, #196/#197/#198/#200 (after its rerun is green)/#202. Human merge
   approval required.
2. Snapshot retirement steps 2–3: remove the import tree's CI audit step and
   regenerated-lockfile path (after #199+#201), verify builds/audits with the
   snapshot absent, then delete `motion-ai-3d-terminal-import/` in its own PR.
3. Next `main.py` extraction domain (market-data routes) with
   route-registration regression tests, preserving URLs/contracts/operation
   IDs — small slices only.

### Session-recovery reconciliation (later 2026-12-12 pass)
- **Recovery verified:** `git fetch origin`; every preserved worktree is
  clean except the PR #197 worktree, whose unfinished gate edit was completed
  and pushed on its existing branch (below). No branches merged, no new PRs.
- **#203 SHA discrepancy resolved from GitHub metadata:** the originally
  reported head `8bb0264d` does not exist in the fetched repo. Actual chain:
  `b37de2f6` (backend FAILED) → `9b5c264d` (import fix; run `48942739878`
  SUCCESS) → current head `f48aad32` (market-data slice; run `48944155523`
  SUCCESS, Backend "Ran 1743 tests"). PR #203 is MERGEABLE/CLEAN at
  `f48aad32`; the `9b5c264d` figure was a superseded intermediate head, not
  a divergence.
- **Test counts reconciled against exact-SHA Actions logs** (Dependency
  audit job carries the landing + Worker `node:test` TAP suites):
  - PR #180 @ `ddbbe1d6` (run `48268066362`): Backend **1734** passed;
    landing 30/30; Worker **21/21**. All 8 quality checks SUCCESS.
  - Phase 5 @ `60f30334` (run `48268105702`): Backend **1770** passed;
    landing 41/41; Worker **34/34**.
  - The user-reported "Worker: 29 passed" matches **no** verified head
    (21 and 34 are the exact-SHA figures); earlier checkpoint values
    (PR Worker 20 / Phase 5 Worker 33) were one commit stale.
  - PR #201 @ `203c07d3`: Backend 1734 passed (run `48944069927` SUCCESS).
  - PR #200 @ `15e026c7` and PR #202 @ `f0ae07ed`: all checks SUCCESS
    (duplicate entries are the `pull_request` + branch re-runs).
- **#197 gate completed** (`0feea88c` → `b33de082` → `56e22d78`, existing
  branch, no new PR): token-bearing `POST /api/research/market-structure`
  now requires the operator credential when the terminal holds
  `MARKET_MIND_API_TOKEN` (fail-closed when the operator token is unset);
  `operatorGate.ts` exports the shared `operatorAuthorized` gate with
  `refreshAuthorized` kept as a compatible alias; the panel supplies the
  header from a password field persisted only in `sessionStorage`.
  Local: landing tests 9/9, `tsc --noEmit`, ESLint and `next build` clean.
  Exact-SHA CI at `56e22d78` **SUCCESS** (run `48945122073`); the follow-up
  blur-commit draft-token refinement at `615a5bad` is likewise **SUCCESS**
  (run `48945632788`, all jobs green).
- **#197 proxy extraction** (`28a31da3`, existing branch): the
  market-structure handler moved to `lib/marketStructureProxy.ts` (route is
  a one-line adapter) with 7 new fail-closed regression tests — local
  landing tests **16/16**, `tsc`, ESLint and `next build` clean. Exact-SHA
  CI at `28a31da3` **SUCCESS** (run `48946103999`, all jobs green). A
  concurrent background agent is still
  refactoring further routes in the same worktree; its uncommitted edits
  were deliberately left untouched (do not commit over them).
- **Production blockers unchanged:** no authorized Vercel/Cloudflare session
  in this shell; remote D1 migration/history/schema unverified and not
  applied; deployed Worker still runs the old fail-open read shape, not
  PR #180 code; production persistence unproven until an approved
  authenticated POST + GET read-back succeeds. Stop before any migration,
  secret change, deployment or production POST pending explicit approval.

### Continuation pass (2026-12-12, later still — recovery + verification)
- **Concurrent-work recovery completed:** the background agent's edits in
  `/tmp/opencode/p5-terminal` (9 modified + 3 new files: read-only proxy
  routes made node-testable via `Response.json`/relative imports, boundary
  tests, env/README docs) were stable from 07:24 UTC with no separate agent
  process; every diff was reviewed, one malformed README bullet fixed, and
  the work committed on #197's existing branch as `e92b797e`. Local:
  landing tests **21/21**, `tsc`, ESLint, `next build` clean. Exact-SHA CI
  at `e92b797e` **SUCCESS** (run `48947849066`; Backend "Ran 1734 tests").
  Worktree clean afterwards; nothing overwritten, reset, or stashed.
- **PRs #188–#204 re-verified (exact-SHA):** all MERGEABLE/CLEAN with all
  checks SUCCESS at their current heads — #188 `c12bc8e7`, #189 `e2d4ba5e`,
  #190 `b81ba35e`, #191 `596adba1`, #192 `04d054a8`, #193 `7de78a72`,
  #194 `e71893b1`, #195 `17fe567a`, #196 `893eeb3c`, #198 `4d497194`,
  #199 `bf5779d6`, #200 `15e026c7`, #201 `203c07d3`, #202 `f0ae07ed`,
  #204 `68fd5188` (docs-only, 2 checks). #182 is already MERGED
  (2026-12-07); its local worktree is preserved/read-only. Dependency
  order unchanged: #201 already contains #199's branch (landing #199 is a
  no-op), #204 stacks on #195, #203 rebases onto #193's readiness change;
  overlaps to sequence: `quality.yml` (#180 vs #199) and terminal
  research-bars routes (#180 vs #197). Nothing merged.
- **Production readiness (read-only probes, 2026-12-12):** PR #180 config
  re-inspected — Worker `market-mind-research-api`, binding `RESEARCH_DB`,
  database `marketmindai` (`af320e4a-…`), migration
  `0001_research_ohlcv_bars.sql` with source-inclusive PK
  `(symbol, interval, timestamp, source)`. Live probes confirm the deployed
  Worker is still the old `market-mind-cloudflare-api`: unauthenticated
  GETs return HTTP 200 (`/api/terminal/five-market`, `/api/skills`,
  `/health`), and a wrong Bearer token is processed (400 validation, not
  401) — i.e. fail-open reads, not PR #180 code. This shell has **no**
  `wrangler`/`vercel` CLI and no `CLOUDFLARE_*`/`VERCEL_*` environment, so
  remote D1 schema and migration history **cannot** be inspected here.
  Exact requirement remains the checklist in
  `docs/CLOUDFLARE-PRODUCTION-CHECKLIST.md` (Phase 5 branch): `whoami` →
  `d1 list/info` → `migrations list --remote` → apply `0001` → set
  `API_TOKEN` + `ALLOWED_INGESTION_SOURCES` secrets → deploy → verify
  unauthenticated rejection, then one labelled-fixture POST + GET
  read-back. Note: that checklist §2 still says PK
  `(symbol, interval, timestamp)` — stale vs the source-inclusive
  migration; do not "fix" the schema to match the checklist.
- **`main.py` extraction continued (#203, new slice):** `GET
  /api/audit/events` moved verbatim to `app/market_audit_routes.py`
  (path/params/response/status codes preserved; operation ID
  `audit_events_api_audit_events_get` regression-tested; `test_audit_api`
  import repointed). Local targeted suites: **41 tests OK** (audit API,
  new registration, operational/market-data registration, route-role
  coverage, authorization). Pushed as `7c2daa26` on #203's existing
  branch; exact-SHA CI **SUCCESS** (run `48947976533`; Backend "Ran 1746
  tests" = 1743 + 3 new). Watchlist/security-audit routes were *not*
  extracted — they depend on main.py ownership/auth helpers, so they are a
  larger slice requiring helper extraction first.
- **Estimates (evidence-based, this pass):** repository remediation
  (draft stack #188–#204 + #180): ~85% — all heads green, only human
  merge-order/approval and rebase sequencing remain. Production readiness:
  ~40% — code, migration, tests and checklist are ready, but zero
  production steps (auth, remote migration, secrets, deploy, read-back)
  have been executed; the deployed Worker remains the old fail-open
  service. Do not raise this estimate until the checklist is executed
  under explicit approval.

### Production-worker mismatch pass (2026-12-12, read-only; strict no-merge/no-deploy rules)
- **Root cause identified:** the workers.dev host segment is the *script
  name* in the account. The script named `market-mind-research-api`
  (URL matches PR #180's `wrangler.toml`) runs legacy code identifying
  itself as `market-mind-cloudflare-api`. Local wrangler logs
  (2026-12-08/09) prove PR #180 code was never deployed from here: every
  `whoami` = "not authenticated", every `d1` = `--local`, every `deploy`
  = `--dry-run`. Behaviour table (deployed vs PR #180: 401 Bearer on
  GET+POST `/api/terminal/research-bars` only) is now checklist §11 in
  `docs/CLOUDFLARE-PRODUCTION-CHECKLIST.md` (Phase 5 branch `076594cd`,
  also fixes that checklist's stale PK line to source-inclusive).
  Dry-run logs labelled the binding `RESEARCH_DB
  (market-mind-research-db)` vs current toml `database_name =
  "marketmindai"` — physical DB identity must be confirmed via
  `d1 list/info` at preflight. Remote D1 schema/migration history
  remains **unverifiable from this shell** (no wrangler auth, no
  `CLOUDFLARE_*` env); nothing was written.
- **HTTP 480 explained as far as evidence allows:** not reproduced on
  any GET/OPTIONS/HEAD probe (200/400/404/405 observed; Python UA gets
  Cloudflare error 1010); status 480 appears nowhere in this repo; PR
  #180 returns 401 for bad/missing Bearer. Remaining plausible source:
  the legacy worker's POST auth path (approval-gated to probe) or an
  edge layer at observation time. A 480 is evidence of the legacy
  deployment, never of PR #180.
- **PR #187 discrepancy flagged:** brief reported head `e82b787e`, but
  GitHub/remote branch show `5cdc2b77` and `e82b787e` is not a valid
  object in the fetched repo. Trust the fetched metadata.
- **Local migration tests:** PR #200 suites re-run locally — **28 tests
  OK** (`test_db_migrations` + `test_market_store` +
  `test_worker_memory`). PR #180 Worker tests re-run locally in a
  detached temp worktree — **21/21 pass**; migration SQL applied to
  local SQLite: source-inclusive PK holds (same candle × 2 providers =
  2 rows), bad-OHLC and non-canonical-timestamp rows rejected by CHECKs,
  lookup index present. Temp worktree removed afterwards.
- **`main.py` extraction continued (#203):** worker-registry /
  intelligence-core(+health/synthesize) / worker-runtime / workers
  routes + `ResearchSynthesisRequest` moved verbatim to
  `app/registry_routes.py` (`7f2f8805`); operation IDs regression-tested
  in new `test_registry_routes_registration`; test imports/patch targets
  repointed (`app.main.*` → `app.registry_routes.*`). Local targeted:
  **32 tests OK** (incl. prior extraction suites + role coverage).
  Exact-SHA CI **SUCCESS** (run `48948781034`, Backend "Ran 1748 tests"
  = 1746 + 2 new). `main.py` now 3,691 lines.
- **Duplicate-service inventory (call-graph based):** connection
  creation is already consolidated — the only raw `sqlite3.connect` in
  `backend/app/` is inside `sqlite_tuning.connect` itself; ~18 modules
  keep thin `_connect()` wrappers repeating env-path
  (`MARKET_MIND_DB`) + mkdir + `row_factory`. Safe next consolidation is
  a path/row-factory helper in `sqlite_tuning` on the DB branch (#200),
  not a forced sweep here. `_get_json` exists in 5 modules with
  differing auth/timeout semantics — do not merge by name alone.
- **Estimates unchanged:** repo remediation ~85%, production readiness
  ~40% (zero production steps executed; deployed legacy Worker still
  live). Approval gates unchanged: merge order, Cloudflare auth +
  migration + secrets + deploy + fixture POST/read-back, operator-token
  provisioning.

### Continuation pass 2 (2026-12-12, strict rules — no merge/deploy/secrets)
- **PR #203 re-verified before work:** head `7f2f8805`, run `48948781034`
  SUCCESS, all 10 checks green, MERGEABLE/CLEAN, draft.
- **Deployed Worker route surface (GET-only enumeration):** live routes
  are `/health` + `/api/health` (200, `market-mind-cloudflare-api`),
  `/api/terminal/five-market` (200), `/api/skills` +
  `/api/skills/{id}` (200/404-detail), and
  `/api/terminal/research-bars` (400 legacy param validation). All other
  probed paths (`summary`, `bars/history`, `workers`,
  `integrations/status`, `providers/status`, `models`, basenames) are
  404 `{"detail":"Not found"}`. PR #180 serves only
  `/api/terminal/research-bars` GET/POST behind Bearer auth (401) — the
  deployed surface matches none of it.
- **Naming vs routing:** the host is a workers.dev script URL, not a
  custom domain — DNS resolves to Cloudflare anycast ranges and the
  certificate CN is `market-mind-research.workers.dev` (account-subdomain
  cert). No `routes`/`custom_domain` exists in any wrangler config in
  this repo; PR #180's toml sets only `name`/`main`/`compatibility_date`
  + the D1 binding, and a workers.dev deploy under that name replaces
  the legacy script in place. Note the main-branch terminal lib
  currently *rejects* `.workers.dev` history hosts ("points to the
  skills Worker"); PR #180's approved-host logic is required before the
  terminal will use the Worker at all.
- **D1 binding/migration history:** still unverifiable without writing —
  wrangler is not installed here (`npx --no-install` fails) and prior
  logs show unauthenticated sessions only. `/health` claims
  `"database":"configured"` for the legacy script, but which physical
  database that binds is unknown. No migration applied, nothing written.
- **`main.py` extraction continued (#203):** catalog cluster
  (`/api/markets`, `/api/system/capabilities`, `/api/instruments`,
  `/api/instrument-master` + identifiers, `ProviderIdentifierRequest`)
  moved verbatim to `app/catalog_routes.py` (`03834e00`); now-unused
  main imports removed; operation IDs regression-tested (4 new tests).
  Local targeted suites **54 tests OK**. Exact-SHA CI **SUCCESS** (run
  `48949680735`, Backend "Ran 1752 tests"). `main.py` now 3,645 lines.
  Next smallest safe slices: `/api/nodes` (trivial) or the
  ownership-helper extraction that watchlist/security-audit routes need.
- **Duplicate-service audit completed (semantics compared, not names):**
  five `_get_json` implementations fall into three classes —
  (a) *identical pair:* `macro_backups._get_json` ≡
  `public_data_backups._get_json` (urllib, timeout 10s, 4 MB cap,
  `provider_policy.LIMITER` seam, same `ProviderError` taxonomy and
  Retry-After surfacing; differed only in where `json.loads` ran);
  (b) *distinct:* `github_pinned_extraction._get_json` (httpx,
  `follow_redirects=False`, 7s timeout, GitHub Accept/UA, 403/429→
  rate-limit `RuntimeError`, 404→`ValueError`); (c) *transport layer:*
  `provider_adapters._get_json` method (capability policy, limiter,
  auth-aware `_raw_get`, no-redirect opener from #190). `four_market_bars._get_json`
  is urllib/10s/ProviderError like (a) but bypasses the limiter and
  hardcodes the CoinGecko label — mergeable only with its label
  parameterized and limiter routing added; left alone this pass.
- **Consolidation executed with tests first (#190 branch):** 3
  characterization tests (`SharedLimitedJsonTests`: identical parsed
  payload, Retry-After→`ProviderError` with 429 detail, invalid-JSON
  rejection, both seams) were added and passed *before* the refactor.
  Then `public_data_backups.fetch_limited_json` became the single
  implementation; both modules' `_get_json` seams delegate to it
  (macro's distinct "non-UTF-8 data" detail text collapses into
  "invalid JSON"; exception type unchanged, no test asserted the text).
  Commit `35db5dab` on `fix/provider-interval-integrity`; local
  public+macro+four_market+provider_adapters suites **129 tests OK**;
  exact-SHA CI **SUCCESS** (run `48949839832`, Backend "Ran 1741 tests"),
  PR #190 MERGEABLE/CLEAN.
- **Green inventory (exact heads, all MERGEABLE/CLEAN, all checks
  SUCCESS at head):** #180 `ddbbe1d6`, #185 `18324ace`, #186 `08fe9d27`,
  #187 `5cdc2b77` (not `e82b787e` — still absent from repo), #188
  `c12bc8e7`, #189 `e2d4ba5e`, #190 `35db5dab`, #191 `596adba1`, #192
  `04d054a8`, #193 `7de78a72`, #194 `e71893b1`, #195 `17fe567a`, #196
  `893eeb3c`, #197 `e92b797e`, #198 `4d497194`, #199 `bf5779d6`, #200
  `15e026c7`, #201 `203c07d3`, #202 `f0ae07ed`, #203 `03834e00`, #204
  (this report). Dependencies unchanged: #201 ⊇ #199, #204 on #195,
  #203 onto #193; overlaps `quality.yml` (#180/#199) and terminal
  research-bars (#180/#197).
- **Blockers/approvals unchanged:** merge sequencing (human), operator
  Cloudflare auth + remote D1 identity/migration + secrets + deploy +
  fixture POST/read-back, #197 operator-token provisioning, optional
  approval-gated invalid-token POST probe for the 480 question.
  Estimates unchanged: repo ~85%, production ~40%.

### Final remediation pass (2026-12-12; stop at human approval gates)
- **PR #180 verified:** head `ddbbe1d6` (unchanged), OPEN non-draft,
  MERGEABLE/CLEAN, all checks SUCCESS at exact SHA (run `48268066362`:
  Backend 1734, landing 30/30, Worker 21/21). Attribution correction: the
  JSON-helper consolidation (`fetch_limited_json`, characterization tests)
  is on **PR #190** (`35db5dab`), not #180; #180's JSON-side change is the
  terminal digest-failure surfacing (`ed2cd5f2`). All 3
  `SharedLimitedJsonTests` re-run green locally; PR #190 exact-SHA CI
  SUCCESS (run `48949839832`, Backend 1741), CLEAN.
- **PR dependency graph (file-overlap computed from live diffs):**
  terminal cluster #180×#197 (6 files: env example, README, package.json,
  tsconfig, research-bars route, market-structure route); workflow cluster
  #180×#199, #180×#201, #199×#201 (`quality.yml`; #201 already contains
  #199's branch, so #199-after-#201 is a no-op — land #201, close #199 as
  superseded, human decision); `main.py` cluster #189/#193/#196/#198/#203
  (each pair shares only `backend/app/main.py`); frontend #186×#187
  (package.json/lockfile), #192×#194 (`frontend/scripts/build.mjs`);
  stacked docs #195→#204 (intended). Everything else (#185, #188, #190,
  #191, #200, #202) is file-disjoint.
- **Safest merge sequence (plan only — nothing merged):**
  1. Independent: #188, #191, #202, #200, #185 (any order).
  2. Frontend: #192 → #194 (build.mjs), then #186 → #187 (lockfile rebase).
  3. `main.py` cluster: #189 (trivial import) → #198 → #196 → #203 →
     #193 last (its readiness honesty change lands in
     `operational_routes.py` after rebase, per that module's note).
  4. Docs/workflow: #201 (includes #199) → #195 → #204 retargeted to main.
  5. Terminal/Worker: #197 → #180 last (second rebases the 6 shared
     terminal files + `quality.yml`; #180 is the production contract and
     should land on the settled tree).
  Each step: rebase → exact-SHA CI green → merge. No step executed here.
- **Remaining safe extractions completed (#203):** `/api/nodes` +
  `/api/brokers/status` → `operational_routes.py` (`9c59123e`; board route
  in main now imports `broker_connection_status` from there; 2 new
  registration/shape tests). Local targeted **47 tests OK**; exact-SHA CI
  **SUCCESS** (run `48950665998`, Backend "Ran 1754 tests"). `main.py`
  now 3,617 lines. Remaining routes needing helpers first: watchlist +
  security-audit (ownership/auth helpers in main).
- **Duplicate inventory finished:** `_get_json` — consolidated identical
  pair only (#190); `github_pinned_extraction` (httpx/no-redirect) and
  `provider_adapters` transport deliberately **not** merged (different
  auth/timeout/retry/error semantics); `four_market_bars` still bypasses
  the limiter with a hardcoded label (parameterize before any merge).
  `_connect` wrappers (~18): connection creation already consolidated in
  `sqlite_tuning` (sole raw `sqlite3.connect`); wrappers uniformly use
  `./data/market_mind.db` (18/19), timeout 10s (auth stores 5s), and own
  per-module `CREATE TABLE` DDL — remaining safe step is a
  path/mkdir/row-factory helper in `sqlite_tuning` on the DB branch, DDL
  stays per-module. Correlation: `correlation.py` (Pearson over stored
  close dicts, for deep_analysis) vs `cross_market_correlation.py`
  (strict ISO+tz bar validation, main route) — semantic overlap,
  distinct contracts; merging is an API decision, not mechanical. Shadow
  modules are a layered stack (session engine ← tracker ← 24h rule), not
  duplicates.
- **Cloudflare read-only re-check:** deployed Worker unchanged —
  `/health` 200 `market-mind-cloudflare-api` even with a wrong Bearer;
  research-bars wrong-token → 400 param validation. No wrangler install,
  no `CLOUDFLARE_*`/`VERCEL_*` env, no wrangler config in this shell →
  remote D1 binding/schema/migration history still unverifiable without
  operator auth; nothing written. Deployment + rollback checklist stands
  at `docs/CLOUDFLARE-PRODUCTION-CHECKLIST.md` §10–§11 (Phase 5 branch
  `076594cd`): preflight (whoami, d1 list/info, migrations list, record
  current script versions) → apply `0001` → verify schema/count →
  secrets → deploy → unauth-rejection + fixture POST/GET read-back
  (`verify:production`) → rollback = redeploy prior script version /
  promote prior Vercel deployment, additive migration left in place, no
  destructive SQL without separate approval.
- **Estimates (final):** repository remediation **~90%** — all PRs green
  at exact heads, extractions/consolidation done with tests first; only
  human merge sequencing + rebase execution remain. Production readiness
  **~40%** — zero production steps executed; legacy fail-open Worker
  still live; every production action gated on explicit approval.

### Phase 5 self-improvement audit (2026-12-12; PR #203 branch `0673a568`)
Truth boundary re-verified on a fresh DB: **550 profiles / 20 departments**,
`execution_mode=deterministic_analytical_handlers`,
`llm_inference_enabled=False`, supervisor `not_started`, 0 tasks, heartbeat
`None`, `continuous_daemon=separate_supervisor_process_required`. There are
**not** 550 independent autonomous agents; profiles are templates routed to
deterministic handlers/shared core. Nothing below is model-weight training.

- **A. Fully operational:** persistent per-worker memory
  (`worker_memory.py`: append-only SQLite, worker-scoped read/recall,
  evidence refs, quality labels; ownership tests green); task queue with
  lease/heartbeat/fencing + per-worker reliability fields
  (`analytical_agent_tasks.list_recent_task_activity`: completion/failure
  rates, attempts, failure-class counts) and per-task quality evaluation;
  recurring-issue detection (`learning_engine.run_feedback_improvement_cycle`:
  dominant reviewer category, fingerprinted deduped proposals);
  paired baseline/candidate staging benchmarks with regression flags,
  repeatability and provenance summaries (`staging_experiments.py`);
  promotion gate recomputing deltas and rejecting forged/missing metrics
  (`research_promotion_review.py`); human-approval proposal/skill-promotion
  lifecycles with JSONL audit (`skill_promotion.py`); supervisor permission
  enforcement (role-gated routes + ownership, existing suites green).
- **B. Partially implemented:** feedback scoring is reviewer-label only
  (descriptive trends, `unverified` excluded — no independent verification);
  skill "promotion" is record-only (approving does not modify catalog
  files); benchmark append-only enforcement lives on unmerged draft #134;
  scheduler/supervisor daemons exist as separate processes but are not
  started by default (fresh-DB evidence above).
- **C. Implemented this pass (were missing):**
  1. **Agent configuration versioning** — new `backend/app/agent_config.py`:
     append-only per-worker version records in the existing DB
     (`agent_config_versions`, PK `(worker_id, version)`), monotonic
     allocation in `BEGIN IMMEDIATE` transactions, mandatory
     human-source linkage (`source_kind`/`source_ref`/`actor`), history
     preserved, reads worker-scoped. Recording a version changes no
     runtime behaviour by itself.
  2. **Automatic post-promotion regression rollback** —
     `PromotionEngine.monitor_promotions()` re-scores approved skills and
     auto-rolls-back (persisted audit event) on score drop ≥ threshold
     (default 10) or status-rank regression vs proposal time; idempotent.
  3. **Index-replacement bug fix** in approve/reject/rollback (matched
     proposal replaced, not `_promotion_events[-1]`) + regression test.
  Tests: `test_agent_config.py` (7: monotonic/history, isolation,
  persistence recovery, validation, missing-version, 16-way concurrent
  writers) + 4 new `test_skill_promotion.py` tests — local targeted run
  **92 tests OK** (incl. memory/ownership/feedback/staging/promotion-review
  suites); exact-SHA CI **SUCCESS** (run `48951871291`, Backend "Ran 1765
  tests" = 1754 + 11 new; first attempt's browser job failed at Playwright
  Chromium install — Microsoft package mirror HTTP 403, tests never ran —
  job rerun succeeded, run conclusion success, PR CLEAN).
- **D. Remaining engineering work:** HTTP routes for `agent_config`
  (module-only this pass; ownership enforcement at API layer to follow the
  `worker_memory` pattern); wire `monitor_promotions` into the supervisor
  cycle (currently callable, not scheduled); planner-only staging plans
  executed by callers (by design); `sqlite_tuning` path/row-factory helper
  for `_connect` boilerplate (DB branch #200); correlation-module
  convergence (API decision); starting supervisor/scheduler daemons in any
  real deployment (operator action, not done here — no production changes).
- **Estimates:** self-improvement engine **~80% operational within its
  stated research-only boundary** (memory/feedback/proposals/evaluation/
  approval/promotion/rollback all test-covered; gaps are API wiring for
  config versions + scheduled monitoring). Production readiness unchanged
  at **~40%**; repository remediation ~90%. No merge/deploy/secret action
  taken; stopped at approval gates.

### Merge completion (2026-12-12, owner-approved publish)
All 21 open PRs were merged to `main` in the documented sequence
(#188, #191, #202, #200, #185, #190 → #192, #194, #186, #187 → #189,
#198, #196, #203 → #193 (conflict resolved: readiness honesty applied in
`operational_routes.py`, `399e1bdd`) → #201 (#199 auto-marked merged via
#201) → #195 → #204 (retargeted to main) → #197 → #180 (conflicts resolved
as the union contract: PR #180 D1/approved-host/POST-only ingestion +
#197 operator gate on refresh and market-structure; `36c0ac75`)).
Final `main` head at merge completion: `1c7915bc`; exact-SHA CI on
`main` **SUCCESS** (run `48954936806`). No new branches or PRs were
created; local branches/worktrees preserved.

**Live-publish status:** merging to `main` is complete and CI-green.
Cloudflare Worker deployment and remote D1 migration were **not**
executed — this shell has no Cloudflare/Vercel credentials (verified:
no tokens in env, wrangler unauthenticated), so they remain gated on the
operator supplying `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` and
executing checklist §10. If the Vercel project is Git-linked to this
repo, pushes to `main` deploy the terminal automatically; that linkage
cannot be verified from here. The deployed legacy Worker
(`market-mind-cloudflare-api`) remains live until a credentialed
`wrangler deploy` replaces it.

### Post-merge SSRF coverage (PR #207, 2026-12-12)
- Production redirect blocking is on `main` via #190 and #205: the canonical
  `backend/app/http_guard.py` now covers `provider_adapters` (including the
  authenticated commodities transport), `four_market_bars`, Yahoo,
  `public_data_backups` (and therefore macro backups through
  `fetch_limited_json`), `exchange_intelligence`, `exchange_relay` and
  `stooq_adapter`.
- PR #206 was opened against a stale base and was closed as superseded; its
  production changes were already present on `main`.
- PR #207 is test-only: loopback 302 tests prove the canonical guard,
  exchange relay and backup probe never contact the redirect target, and a
  source-level assertion prevents a fixed-host adapter from reverting to
  `urllib.request.urlopen`. Local: 4/4 tests OK; CI pending.

### Agent configuration API (PR #208, 2026-12-12)
- Mounted the existing append-only `agent_config` store under
  `/api/workers/{worker_id}/config-versions` (list, current, exact version,
  append). Reads and writes require the `operator` role when user auth is
  enabled; local development remains open like the rest of the API.
- The actor recorded on each version comes from the authenticated principal
  (`local-operator` only when auth is disabled), never from a request-body
  field. A `SENSITIVE_ROUTE_POLICY` entry keeps authorization reporting in
  sync with the route dependency.
- Local tests: 4 API tests + route-role coverage OK; full backend suite
  **1815 run, OK (1 skipped)**; PR CI **SUCCESS** (run `48976848515`,
  Backend "Ran 1876 tests" on the merge ref; all other jobs green). This is
  record-keeping only: it does not apply configuration to runtime workers,
  train models, or start agent execution.
