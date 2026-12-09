# Phase 8 — Production recovery report

Date: 2026-12-09

## Exact checkpoint

- Main: `6afaaa203b438b5fecaead8e61c8d73e53a69d19`
- PR #180: `fix/cloudflare-d1-history-contract` at
  `d4d38c67ed73f468b7b3431b96c23dff02ee6e82`
- Phase 5 code checkpoint: `feat/real-liquidity-terminal` at
  `c61ed5eb9b8f2cc3d5e9852a61ecc000e3609615`
- PR #180: OPEN, CLEAN, 50/50 review threads resolved
- Preserved worktrees are clean. No merge, deployment, migration, secret change
  or production write was performed.

## Priority 0 — deployed Worker authentication

### Observed deployed routes (GET only)

The deployed Worker hostname returns HTTP 200 without valid authentication for:

- `/health` — service metadata (`market-mind-cloudflare-api`,
  `research_read_only`, database `configured`, quotes `not_connected`)
- `/api/health` — same health payload
- `/api/terminal/research-bars?symbol=BTCUSD&interval=4h`
  - no Authorization header;
  - wrong scheme;
  - wrong bearer token;
  - bare `Bearer`.
- `/api/terminal/five-market`
- `/api/terminal/five-market/summary`
- `/api/skills`
- `/api/skills/{skillId}`

The historical-bars response uses an old shape with `data_note: Stored Binance
public historical OHLCV.` and `execution:{paper_trading,broker_execution,
real_money,order_routing}`. It returned `available:false`, `count:0`, empty
bars for BTCUSD/4h.

Probed routes returning 404 include root, OpenAPI/docs, four-market aliases,
terminal providers/history/analytics/intervals, market-data routes, liquidity,
derivatives snapshot, daily, integrations, providers/status, auth/me, workers,
agents, signals and scan.

No production POST was attempted. Therefore deployed ingestion auth behavior is
unconfirmed, but the read route is behaviorally fail-open.

### Repository implementation comparison

The deployed source strings (`market-mind-cloudflare-api`,
`Stored Binance public historical OHLCV.`) were not found in repository
branches. The deployed Worker is therefore a different implementation from
PR #180/Phase 5.

Repository Worker policy:

- Only `/api/terminal/research-bars` is a data route.
- GET and POST both require valid Bearer authentication before parameter
  parsing or D1 access.
- Missing/blank/non-string configured `API_TOKEN` fails closed.
- Missing/malformed/wrong-scheme/wrong/multi-token Authorization headers fail
  closed.
- Wrong path returns 404 and wrong method returns 405 with no data.
- There is no public data-health route in the PR implementation.

## Priority 1 — D1 integrity

Committed config on both branches:

```toml
binding = "RESEARCH_DB"
database_name = "marketmindai"
database_id = "af320e4a-4142-419e-aa26-bd988c8077b0"
```

Migration `0001_research_ohlcv_bars.sql`:

- additive only: `CREATE TABLE IF NOT EXISTS` and `CREATE INDEX IF NOT EXISTS`;
- no destructive SQL or sample rows;
- canonical UTC checks using `IS strftime(...)`;
- finite bounded OHLCV, positive low, non-negative volume, OHLC bounds;
- non-blank source and `status='historical'`;
- primary key `(symbol, interval, timestamp)`;
- lookup index `(symbol, interval, timestamp DESC)`.

Local verification:

- Fresh local D1 applied the migration cleanly.
- Re-running migration list reported no migrations to apply.
- `research_ohlcv_bars` table and lookup/autoindex present.
- Local row count 0 before fixture tests.
- Worker local tests proved canonical UTC normalization, provenance validation,
  OHLCV bounds, atomic rollback, explicit empty reads and duplicate upsert.

Remote verification remains blocked: no Cloudflare token/Account ID or connector
is available in this shell. Remote migration history, table/index schema and
row count were not confirmed. The database UUID was not treated as Account ID.

### Source and duplicate integrity

- Worker POST now requires `ALLOWED_INGESTION_SOURCES`. Missing/blank variable
  produces an empty set and ingestion fails closed.
- Duplicate allowlist entries collapse through `Set`; whitespace around entries
  is trimmed.
- Unknown sources return distinct 400 detail:
  `source is not in ALLOWED_INGESTION_SOURCES`.
- Reads are not filtered by the ingestion allowlist.
- Verified locally on both implementations: missing, blank, duplicate-entry,
  unknown and valid sources behave as above.
- Verified locally: two allowlisted providers posting the same candle overwrite
  one another; count remains 1 and last source/close wins. This matches the D1
  single-source-per-candle design but differs from SQLite, whose primary key
  includes `source` and preserves per-source observations.

## Priority 2 — Vercel integration

- GitHub integration is connected to
  `djny45s-projects/motion-ai-3d-terminal`.
- Successful Vercel status deployments exist for current PR/Phase 5 heads.
- No local Vercel CLI session, project-link metadata, connector or `VERCEL_*`
  variables are available here, so Production/Preview/Development env names and
  targets could not be inspected. No values were revealed or changed.
- Public production `/api/health`: HTTP 200, database connected,
  provider-unavailable.
- Public production `/api/research-bars`: stale build; returns
  `backend-historical-research` and says the history URL points to the skills
  Worker. Current branch code instead expects the exact approved Worker host and
  returns `cloudflare-d1-historical-research`.
- Public production `/api/five-market` and `/api/skills` return old-shape data;
  newer `/api/liquidity`, `/api/research/derivatives`, `/api/research/daily`
  and `/api/research/intelligence` return HTML 404s. This confirms the reachable
  production deployment is stale and not the current branch build.
- Current branch Vercel server routes read history tokens only server-side;
  browser components import erased types only and call same-origin routes.

## Priority 3 — Data integrity

Verified in repository/local tests:

- Unavailable providers return explicit unavailable states, not generated prices.
- Historical REST snapshots are labelled HISTORICAL, not live.
- Provider source, event timestamp, retrieval timestamp and interval are retained
  in normalized payloads/tests.
- Failed providers produce UNAVAILABLE with reasons.
- Duplicate ingestion is idempotent within a source identity at the Worker/D1
  layer, but cross-provider same-candle writes overwrite by design.
- Historical GET returns only rows passing provenance/format validation; invalid
  stored rows are withheld with a warning.
- Hyperliquid missing event time is explicit; USD OI is derived and labelled.
- OKX symbol routing validates returned `instId` and rejects mismatches.

Production data integrity remains unproven because the deployed Worker/Vercel
builds are stale/different and remote D1 state is unverified.

## Priority 4 — tests

Local results recorded for this phase:

- Phase 5 Worker: 33 passed, typecheck passed, audit 0 vulnerabilities.
- PR #180 Worker from Phase 4: 20 passed, typecheck passed.
- Focused backend scheduler/skill suite: 49 passed.
- Backend full suite: **1,770 tests, OK (skipped=1)** in 431.983s.
- Prior exact-head CI:
  - PR #180 `d4d38c67`: run `48193568733`, success, 8/8 jobs.
  - Phase 5 `c61ed5eb`: run `48193569969`, success, 8/8 jobs.

No test result is claimed unless listed above or in CI.

## Confirmed vulnerabilities / discrepancies

1. **Critical:** Deployed Worker historical GET fails open (HTTP 200 without
   valid auth).
2. **Critical:** Deployed Worker exposes additional unauthenticated GET routes
   (`/health`, `/api/health`, five-market, summary, skills, skill detail).
3. **High:** Deployed Worker source differs from PR #180; response shape and
   health identity differ.
4. **High:** Vercel production domain serves a stale build and does not exercise
   the current history bridge.
5. **Medium:** Remote D1 schema/migration/row count unverified.
6. **Medium:** D1 single-source overwrite can silently replace another
   provider's observation at the same candle.
7. **Medium:** Source allowlist proves configured source identity only; it does
   not cryptographically prove provider origin. Signed provenance remains future work.
8. **Low:** Repository PR Worker has no public health route; deployed health is
   public by contrast. Intent must be decided before replacement.

## Fixed repository issues

- Missing/blank Worker token fails closed.
- Malformed bearer headers fail closed.
- Missing/blank `ALLOWED_INGESTION_SOURCES` disables ingestion.
- Unknown ingestion sources return a distinct 400 detail.
- Workerd entry-module constant exports moved to `constants.ts`.
- Daily scheduler claim is compare-and-swap fenced with stale reclaim; duplicate
  scheduler polls advance without another archive revision.
- Skill cadence version history aligns with promotion version helper (`1.0.0`).

## Remaining production blockers

1. Authorized Vercel session to inspect env names/targets.
2. Authorized Cloudflare session to verify account, D1 UUID, migration history,
   schema, indexes and row count.
3. Explicit approval for remote D1 migration.
4. Explicit approval for Worker secret configuration, including allowlist.
5. Explicit approval to deploy/replace production Worker.
6. Explicit approval to confirm Vercel history variables and promote current build.
7. Explicit approval for authenticated production write/read-back.
8. Decide whether deployed `/health` and public skills/five-market routes are
   intentional; PR implementation does not expose them from the Worker.

## Rollback plan

- Worker: redeploy the prior known-good Worker version ID recorded before
  replacement; re-run auth/read checks. Do not delete D1 data as rollback.
- D1: migration is additive. Preferred rollback is to leave the empty/new table
  and index in place while rolling back application code. Dropping data requires
  separate destructive approval and a row-count/backup record.
- Vercel: promote the previous production deployment ID; restore only changed
  history variables through approved procedures; retest endpoints.
- Secrets: restore previous values only through approved secret procedures;
  never print values.

## Separate approvals required

- Vercel read-only env inspection.
- Cloudflare read-only account/D1 inspection.
- Remote D1 migration.
- Worker secret configuration.
- Worker deployment/replacement.
- Vercel environment-variable change.
- Vercel production promotion/redeploy.
- Authenticated production POST and GET read-back.

Production persistence is not claimed.
