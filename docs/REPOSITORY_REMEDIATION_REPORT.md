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
