# Cloudflare Worker and D1 production checklist

Status: **not deployed / not verified**. The repository contains the Worker,
migration and tests, but the account owner must supply the real Cloudflare
resources and approve deployment. No production persistence is claimed until
an authenticated POST and authenticated GET read-back are demonstrated.

## 1. Account-owner prerequisites

Required in the operator environment or CI secret store (values must never be
printed, committed, sent to agents or exposed through `NEXT_PUBLIC_*`):

| Name | Purpose |
| --- | --- |
| `CLOUDFLARE_API_TOKEN` | Wrangler authorization with Workers/D1 permissions |
| `ALLOWED_INGESTION_SOURCES` | Comma-separated canonical source IDs allowed to POST; ingestion fails closed when unset/blank |
| `CLOUDFLARE_ACCOUNT_ID` | Target Cloudflare account |
| Worker `API_TOKEN` | Bearer secret validated by the Worker |
| `MARKET_MIND_HISTORY_API_TOKEN` | Same Worker bearer token, stored server-side in the terminal |
| `MARKET_MIND_INGEST_TOKEN` | Separate operator gate for the Next.js ingestion route |
| `MARKET_MIND_API_URL` | Reachable FastAPI backend base URL |
| `MARKET_MIND_API_TOKEN` | Optional FastAPI bearer token, distinct from the Worker token |
| `FRONTEND_ORIGINS` | Exact browser origins allowed by FastAPI CORS |
| `MARKET_MIND_VERCEL_BYPASS` | Optional protected-preview bypass, server-side only |
| `DATABASE_URL` | Optional terminal PostgreSQL snapshot store; not D1 |
| `SIFTING_API_KEY` | Optional commodity provider access; not required for Worker/D1 |

The D1 database UUID is configuration, not a credential, and must not be
confused with the Cloudflare Account ID. The binding is configured as:

- `binding = "RESEARCH_DB"` (unchanged, used by Worker code)
- `database_name = "marketmindai"`
- `database_id = "af320e4a-4142-419e-aa26-bd988c8077b0"`

The Account ID, API token and Worker secrets are supplied only through the
operator environment or CI secret store.

## 2. Create and migrate the real D1 database

Run from `worker/research-history` with Wrangler authenticated:

```bash
npx --no-install wrangler whoami
npx --no-install wrangler d1 list
npx --no-install wrangler d1 info marketmindai
# The database already exists; do not run d1 create.
npx --no-install wrangler d1 migrations list RESEARCH_DB --remote
npx --no-install wrangler d1 migrations apply RESEARCH_DB --remote
npx --no-install wrangler d1 execute RESEARCH_DB --remote \
  --command "SELECT name, sql FROM sqlite_master WHERE type='table' AND name='research_ohlcv_bars';" --json
npx --no-install wrangler d1 execute RESEARCH_DB --remote \
  --command "SELECT COUNT(*) AS total_rows FROM research_ohlcv_bars;" --json
```

`d1 list`/`d1 info` are database-selection checks. The database already exists
as `marketmindai`; do not create another database or overwrite existing data.
Record the chosen database name/UUID and migration status, but never print
account tokens.

Verify the migration reports `0001_research_ohlcv_bars.sql` as applied. The
table must contain canonical UTC checks, finite OHLCV checks, provenance/status
constraints and primary key
`(symbol, interval, timestamp, source)` (source-inclusive: different
providers retain separate observations and cannot overwrite one another).

## 3. Configure secrets and deploy

```bash
# Interactive secret entry avoids placing the value in shell history.
npx --no-install wrangler secret put API_TOKEN
npx --no-install wrangler secret put ALLOWED_INGESTION_SOURCES
npx --no-install wrangler deploy --config wrangler.toml
```

The approved production hostname is:

```text
https://market-mind-research-api.market-mind-research.workers.dev
```

Do not use a different `workers.dev` host in the terminal. The client enforces
this exact HTTPS origin.

## 4. Configure the terminal server environment

Set these only in the server-side deployment environment:

```text
MARKET_MIND_HISTORY_API_URL=https://market-mind-research-api.market-mind-research.workers.dev
MARKET_MIND_HISTORY_API_TOKEN=<Worker API_TOKEN>
MARKET_MIND_INGEST_TOKEN=<separate operator token>
MARKET_MIND_API_URL=<FastAPI base URL>
MARKET_MIND_API_TOKEN=<optional FastAPI token>
FRONTEND_ORIGINS=<exact browser origins>
```

Never expose these values to browser bundles, logs, screenshots or agent
prompts. `MARKET_MIND_API_TOKEN` is for FastAPI and must not be reused as the
Worker token.

## 5. Verify authentication and read behavior

1. Unauthenticated GET must be rejected (401/403).
2. Authenticated GET for one symbol/interval must return either:
   - HTTP 200 with matching symbol/interval and valid bars, or
   - HTTP 200 with `available:false`, `count:0`, `bars:[]` for a verified empty
     scope.
3. A single empty GET does not prove the whole table is empty.
4. DNS/404/5xx proves nothing about stored rows.

## 6. Verify ingestion and read-back

Use a clearly labelled non-market fixture and exactly one symbol per request.
The fixture must be `status: "historical"` with canonical UTC timestamps, valid
OHLCV and a source such as `phase1-verification-fixture`; it must not be
presented as a real market price.

```text
POST /api/research-bars?symbols=PHASE1TEST&interval=4h
x-market-mind-ingest-token: <operator token>
Content-Type: application/json

{"bars":[{...one valid historical fixture...}]}
```

Expected route behavior:

- HTTP 400: missing/multiple/invalid `symbols`, unsupported interval, malformed
  JSON, or missing `bars` array.
- HTTP 401: missing/mismatched `x-market-mind-ingest-token` at the Next.js
  route.
- HTTP 502: Worker request/response failure, including a rejected Worker
  bearer token.
- HTTP 200: inspect `enabled`, `available`, `count`, `bars`, source and
  timestamps; do not claim persistence solely from the status code.

Then perform authenticated GET for the same symbol/interval and verify:

- the same source and canonical timestamps are returned;
- OHLCV matches the fixture;
- the D1 row count increased as expected;
- a second GET is stable and no duplicate candle exists.

Record URL, timestamp, schema/migration status, row count and outcomes without
recording secret values.

### Production verifier

A verifier is provided at `worker/research-history/scripts/verify-production.mjs`
and exposed as `npm run verify:production`. It enforces the exact HTTPS Worker
host, refuses missing credentials, checks unauthenticated rejection, validates
symbol/interval identity, canonical UTC timestamps, ordering, non-duplication,
OHLCV bounds, provenance and source aggregation.

```bash
# Read-only: no writes.
npm run verify:production

# Only after explicit approval: writes the labelled PHASE3TEST fixture,
# reads it back, then re-posts an update to prove upsert without duplication.
npm run verify:production -- --write

# Through the existing terminal ingestion route instead of the Worker:
npm run verify:production -- --target=terminal   # read-only
npm run verify:production -- --target=terminal --write
```

The terminal target additionally requires `MARKET_MIND_TERMINAL_URL` and, for
writes, `MARKET_MIND_INGEST_TOKEN`. For the direct Worker `--write` check, the
fixture source `phase3-verification-fixture` must be temporarily present in
`ALLOWED_INGESTION_SOURCES` under explicit approval, then removed if it is not
an approved production source. The verifier distinguishes 400/401/502 from
success. It reports only scoped row counts; the global D1 row count comes from
the `wrangler d1 execute` command above.

## 7. Browser and release verification

1. Configure the protected preview with the backend and Worker variables.
2. Run the classic terminal and 3D terminal against that preview.
3. Verify real provider observations, provenance and freshness labels.
4. Verify fail-closed behavior for unavailable feeds: no price, depth,
   heatmap, funding, OI, liquidation values or fabricated agent activity.
5. Run backend/frontend/3D/Worker tests, security scans, typecheck, lint and
   production builds.
6. Record deployment evidence separately from local Chromium evidence.

## 8. Local validation already executed

The following were run without production authorization:

- `wrangler whoami`: unauthenticated, so no deployment was attempted.
- `wrangler deploy --dry-run`: pass; `RESEARCH_DB` binding shown for `marketmindai`.
- Local D1 migration: `0001_research_ohlcv_bars.sql` applied to a temporary
  local state directory.
- `wrangler dev --local` with workerd: initially failed because the Worker entry
  exported non-handler constants. Fixed by moving constants to
  `src/constants.ts`; the Worker entry now exports only the handler.
- `npm run verify:local` against the real workerd runtime: unauthenticated GET
  rejected with 401; authenticated empty read; fixture POST; GET read-back with
  matching values and provenance; duplicate POST updated the same candle
  without increasing the scoped row count (0 → 1 → 1). Local D1 row count and
  unique-candle count both 1, with canonical timestamps.
- Evidence: `docs/external-evidence/phase3-local-worker-runtime.json`.

This local runtime evidence validates the Worker contract. It is not production
deployment or persistence evidence.

## 9. Approval gates

- No deploy without explicit owner approval.
- No merge without explicit owner approval.
- No production database write except the approved verification fixture.
- No production persistence claim until POST and GET read-back are demonstrated.
- No broker execution, wallet signing or order routing is introduced.

## 10. Phase 6 release sequence and rollback (approval required)

Current intended targets:

- Vercel project: `djny45s-projects/motion-ai-3d-terminal`
- Worker name: `market-mind-research-api`
- Worker host: `https://market-mind-research-api.market-mind-research.workers.dev`
- D1 binding: `RESEARCH_DB`
- D1 database: `marketmindai` (`af320e4a-4142-419e-aa26-bd988c8077b0`)
- Worker secret: `API_TOKEN`
- Vercel history variables: `MARKET_MIND_HISTORY_API_URL`,
  `MARKET_MIND_HISTORY_API_TOKEN`, `MARKET_MIND_INGEST_TOKEN`

Do not run the production-changing steps below without explicit approval for
each stage.

### Preflight (read-only)

```bash
cd worker/research-history
npm ci --ignore-scripts
npm test
npm run typecheck
npx --no-install wrangler whoami
npx --no-install wrangler d1 list --json
npx --no-install wrangler d1 info marketmindai --json
npx --no-install wrangler d1 migrations list RESEARCH_DB --remote
```

Confirm the account identity from `wrangler whoami` separately from the D1
database UUID. Do not print any token value.

### Migration (approval required)

```bash
npx --no-install wrangler d1 migrations apply RESEARCH_DB --remote
npx --no-install wrangler d1 execute RESEARCH_DB --remote \
  --command "SELECT name, sql FROM sqlite_master WHERE type='table' AND name='research_ohlcv_bars';" --json
npx --no-install wrangler d1 execute RESEARCH_DB --remote \
  --command "SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='research_ohlcv_bars';" --json
npx --no-install wrangler d1 execute RESEARCH_DB --remote \
  --command "SELECT COUNT(*) AS total_rows FROM research_ohlcv_bars;" --json
```

### Worker secret and deployment (approval required)

```bash
npx --no-install wrangler secret put API_TOKEN
npx --no-install wrangler deploy --config wrangler.toml
```

Record the deployed Worker version ID returned by Wrangler. Do not overwrite
existing secrets silently; rotate only under an explicit approval.

### Vercel configuration and promotion (approval required)

In the existing Vercel project, confirm or set only these names in the intended
targets:

```text
MARKET_MIND_HISTORY_API_URL=https://market-mind-research-api.market-mind-research.workers.dev
MARKET_MIND_HISTORY_API_TOKEN=<existing Worker API_TOKEN, server-side only>
MARKET_MIND_INGEST_TOKEN=<existing separate operator token, server-side only>
```

Then promote/redeploy the explicitly approved commit. Verify production
`/api/research-bars` no longer returns the obsolete
`backend-historical-research` origin.

### Authenticated verification (approval required for writes)

```bash
npm run verify:production
npm run verify:production -- --write
```

Success requires unauthenticated rejection, authenticated POST, authenticated
GET read-back of the same record, canonical UTC timestamps, provenance,
OHLCV validation and duplicate-upsert behavior. Do not claim persistence from
HTTP 200 alone.

### Rollback

Worker rollback:

1. In Cloudflare, redeploy the previously known-good Worker version ID
   recorded before deployment, or revert the Worker configuration commit and
   redeploy the prior source after approval.
2. Re-run unauthenticated and authenticated GET checks.
3. Do not delete D1 data as a rollback step unless a separate destructive
   approval is given.

D1 rollback:

- The migration is additive (`CREATE TABLE/INDEX IF NOT EXISTS`) and contains
  no destructive SQL. Preferred rollback is to leave the empty table/index in
  place and redeploy the prior Worker/Vercel build.
- Do not drop `research_ohlcv_bars` or delete rows without explicit destructive
  approval and a backup/row-count record.

Vercel rollback:

1. Promote the previous production deployment ID in Vercel.
2. Remove or restore only the history variables changed for this release.
3. Re-test `/api/health` and `/api/research-bars` and record the deployment ID
   and commit SHA.

Secret rollback:

- Restore the previous Worker `API_TOKEN` only through the approved secret
  procedure; never print or commit either value.
- Rotate the Vercel-side history token to match if it was changed.

## 11. Worker-name/code mismatch findings (2026-12-12, read-only probes)

The URL host segment is the **script name** in the Cloudflare account; the
code identity string is whatever the deployed source returns. On
2026-12-12 the approved host
`https://market-mind-research-api.market-mind-research.workers.dev`
therefore resolves to a script named `market-mind-research-api` whose
deployed code is **not** PR #180's Worker:

| Probe (GET, curl) | Deployed worker | PR #180 code |
| --- | --- | --- |
| `/health` no/wrong token | HTTP 200 `{"service":"market-mind-cloudflare-api","mode":"research_read_only","database":"configured"}` | 404 (no such route) |
| `/api/terminal/five-market` no/wrong/empty token | HTTP 200, token ignored | 404 (no such route) |
| `/api/skills` wrong token | HTTP 200, token ignored | 404 (no such route) |
| `/api/terminal/research-bars?symbols=BTCUSD&interval=4h` no/wrong token | HTTP 400 `Unsupported crypto symbol or interval` (auth not consulted) | HTTP 401 `Unauthorized` (Bearer `API_TOKEN` required for GET and POST) |
| `OPTIONS`/`HEAD` | HTTP 405 | GET/POST only on the one route |
| Unknown path | HTTP 404 `Not found` | 404 |

Conclusions:

1. The deployed script is a legacy five-market/skills read-only worker
   (`market-mind-cloudflare-api` in its own `/health` payload) occupying
   the `market-mind-research-api` script name/URL. PR #180's `name =
   "market-mind-research-api"` in `wrangler.toml` matches the URL, but
   its code has never been deployed to that name.
2. Local wrangler logs (`~/.config/.wrangler/logs`, 2026-12-08/09) prove
   why: every `whoami` reported "not authenticated", every `d1` command
   ran `--local`, and every `deploy` was `--dry-run`. No remote migration
   or deployment was ever executed from this environment. The dry-run
   binding label then read `RESEARCH_DB (market-mind-research-db)` while
   the current `wrangler.toml` says `database_name = "marketmindai"` —
   resolve which physical database exists via `d1 list/info` in the §10
   preflight before applying anything.
3. **HTTP 480:** not reproduced on any GET/OPTIONS/HEAD probe; the status
   appears nowhere in this repository's code, and PR #180 returns 401
   for missing/wrong Bearer tokens. Remaining plausible sources are the
   legacy worker's POST auth path (not probed — production POSTs need
   explicit approval) or an edge/proxy layer at observation time. Treat
   any 480 as evidence of the legacy deployment, not of PR #180.
4. Before deploying (§10), record the currently deployed script version
   IDs (`wrangler deployments list` / versions) as the rollback target,
   and re-check `/health` after deployment: PR #180 code has no `/health`
   route, so a post-deploy 200 with `market-mind-cloudflare-api` means
   the legacy script is still live.
