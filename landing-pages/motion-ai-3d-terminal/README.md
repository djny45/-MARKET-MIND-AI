# MARKET MIND AI — 3D Research Terminal

The standalone Next.js research terminal preserves its existing 3D visual interface. Historical OHLCV is served through the Cloudflare research Worker and persisted in Cloudflare D1. The FastAPI research backend and the terminal's optional PostgreSQL database are separate services.

## Historical bars: Cloudflare Worker → D1

The terminal's server-side adapter reads stored bars from:

`GET https://market-mind-research-api.market-mind-research.workers.dev/api/terminal/research-bars?symbol=BTCUSD&interval=4h&limit=500`

Explicit ingestion uses:

`POST https://market-mind-research-api.market-mind-research.workers.dev/api/terminal/research-bars?symbol=BTCUSD&interval=4h&limit=500`

The Worker authenticates with `Authorization: Bearer <API_TOKEN>`. Set the same secret in Vercel as server-side `MARKET_MIND_API_TOKEN`; do not use a `NEXT_PUBLIC_` variable. `MARKET_MIND_HISTORY_API_URL` must be the exact approved HTTPS Worker origin.

The Worker GET response is `{ symbol, interval, available, count, bars, source, status, retrieved_at, data_note }`. Each stored bar includes `timestamp`, numeric OHLCV fields, `source`, `status: "historical"`, and `retrieved_at`. A successful GET with `available: false` and `bars: []` is an empty D1 result, not an ingestion failure.

Ordinary page load and polling call GET only. They never trigger ingestion. Explicit ingestion is available only through the protected Next.js POST route and requires `MARKET_MIND_INGEST_TOKEN` in addition to the Worker's `API_TOKEN`. Apply Vercel Firewall rate limiting to that POST route before exposing it beyond the operator.

## Keep service contracts separate

| Variable | Service | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Terminal PostgreSQL | Terminal application persistence; not D1 |
| `MARKET_MIND_API_URL` | Existing FastAPI backend | Independent health / five-market adapters |
| `MARKET_MIND_API_TOKEN` | FastAPI and Worker bearer credential | Do not reuse unless the two services intentionally share a credential |
| `MARKET_MIND_HISTORY_API_URL` | Cloudflare Worker | D1 historical OHLCV base URL |
| `MARKET_MIND_INGEST_TOKEN` | Next.js | Additional gate for the explicit ingestion POST |

Never assume Vercel PostgreSQL or the FastAPI SQLite store is the Cloudflare D1 database.

## Data integrity and display

Bars are accepted only when timestamps are parseable, OHLCV values are finite, OHLC bounds are consistent, volume is nonnegative, source is present and status is `historical`. Source and `retrieved_at` are preserved. Historical data is never labelled live or execution-grade. No synthetic prices are substituted.

## Verification

From this directory run:

```bash
npm ci
npm run typecheck
npm run lint
npm run build
```

The deployment still requires an authenticated Vercel-runtime GET check against the Worker and confirmation that D1 has rows. Do not claim data is populated until the Worker POST succeeds and the D1 row count and subsequent GET response are verified.
