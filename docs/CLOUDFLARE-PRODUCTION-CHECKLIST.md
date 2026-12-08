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

The D1 database UUID is configuration, not a credential, but it must identify
the real database. `OWNER_SUPPLIED_D1_DATABASE_ID` in `wrangler.toml` must be
replaced through the approved configuration process before deployment.

## 2. Create and migrate the real D1 database

Run from `worker/research-history` with Wrangler authenticated:

```bash
npx --no-install wrangler d1 create market-mind-research-db
# Put the returned database UUID in wrangler.toml through the approved change
# process. Do not use the placeholder in production.
npx --no-install wrangler d1 migrations apply RESEARCH_DB --remote
npx --no-install wrangler d1 execute RESEARCH_DB --remote \
  --command "SELECT name FROM sqlite_master WHERE type='table' AND name='research_ohlcv_bars';"
```

Verify the migration reports `0001_research_ohlcv_bars.sql` as applied. The
table must contain canonical UTC checks, finite OHLCV checks, provenance/status
constraints and primary key `(symbol, interval, timestamp)`.

## 3. Configure secrets and deploy

```bash
# Interactive secret entry avoids placing the value in shell history.
npx --no-install wrangler secret put API_TOKEN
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

## 7. Browser and release verification

1. Configure the protected preview with the backend and Worker variables.
2. Run the classic terminal and 3D terminal against that preview.
3. Verify real provider observations, provenance and freshness labels.
4. Verify fail-closed behavior for unavailable feeds: no price, depth,
   heatmap, funding, OI, liquidation values or fabricated agent activity.
5. Run backend/frontend/3D/Worker tests, security scans, typecheck, lint and
   production builds.
6. Record deployment evidence separately from local Chromium evidence.

## 8. Approval gates

- No deploy without explicit owner approval.
- No merge without explicit owner approval.
- No production database write except the approved verification fixture.
- No production persistence claim until POST and GET read-back are demonstrated.
- No broker execution, wallet signing or order routing is introduced.
