# MARKET MIND AI — 3D Research Terminal (standalone Next.js app)

This application is a research/education interface. Its 3D visualization and existing layout are preserved. The existing FastAPI backend, terminal PostgreSQL database and Cloudflare D1 research Worker are separate services with separate contracts.

> **Data honesty:** simulated UI fixtures are not verified prices, provider observations or independently validated agent performance. Historical bars are labelled HISTORICAL, with provider source and retrieval time preserved. No broker execution, order routing or live trading exists here.

## Repository layout

```text
landing-pages/motion-ai-3d-terminal/  Next.js terminal
frontend/                             Existing Vite interface
backend/                              Existing FastAPI research backend
Cloudflare Worker                     Separate D1-backed research API
```

Run commands from this directory:

```bash
npm ci
npm run typecheck
npm run lint
npm run build
npm run dev
```

## Service boundaries

| Variable | Service | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Terminal PostgreSQL | Terminal application persistence; not Cloudflare D1 |
| `MARKET_MIND_API_URL` | FastAPI backend | Independent read-only health/five-market adapters |
| `MARKET_MIND_API_TOKEN` | Server-side bearer token | Configured to match the Cloudflare Worker's `API_TOKEN` only when intentionally shared |
| `MARKET_MIND_HISTORY_API_URL` | Cloudflare Worker | D1 historical OHLCV origin |
| `MARKET_MIND_INGEST_TOKEN` | Next.js route | Additional gate for explicit ingestion POST |

Do not point the FastAPI adapter at a Cloudflare Worker or assume PostgreSQL/SQLite is the D1 database.

## Cloudflare D1 historical OHLCV contract

Read stored D1 rows:

`GET /api/terminal/research-bars?symbol=BTCUSD&interval=4h&limit=500`

Explicit provider ingestion and persistence:

`POST /api/terminal/research-bars?symbol=BTCUSD&interval=4h&limit=500`

The Worker expects `Authorization: Bearer <API_TOKEN>` if its `API_TOKEN` secret is configured. The Vercel server variable `MARKET_MIND_API_TOKEN` must contain the matching credential. Never expose it through `NEXT_PUBLIC_*`.

Worker responses contain `symbol`, `interval`, `available`, `count`, `bars`, `source`, `status`, `retrieved_at` and `data_note`. Each bar contains timestamp, numeric OHLCV, source, historical status and retrieved_at.

A successful GET with `available: false` and `bars: []` is a successful empty D1 read; it is not a provider failure. Page load and periodic polling call GET only. Ingestion is not triggered by polling. The Next.js POST route additionally requires `MARKET_MIND_INGEST_TOKEN`; configure a strong operator-controlled secret and apply Vercel Firewall rate limiting before making this route available to operators.

## Data validation

Bars are accepted only with parseable timestamps, finite OHLCV values, valid OHLC bounds, nonnegative volume, a non-empty provider source, and `status: "historical"`. Source and retrieval time are retained. No data is relabelled live, and no synthetic rows are substituted.

## Environment setup

Copy `.env.example` to `.env.local`. Set the D1 Worker origin and credentials only in server-side environment variables. Keep the FastAPI base URL separate. Never commit real credentials. The deployment requires an authenticated Vercel-runtime GET check and a non-zero D1 row count before reporting historical feed availability.

## Validation boundary

The source change is build-checked on the Vercel preview. A successful build does not prove authentication, upstream provider access or D1 population. Verify those separately: authenticated GET, explicit authorized POST, D1 row count, then subsequent GET. Keep production deployment separate until those checks pass.

## Research-only boundary

Permitted: observation, visualization, historical analysis, data-quality monitoring and education. Absent: broker routing, wallet access, transaction signing, autonomous live trading and real-money execution.
