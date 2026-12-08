# Storage and deployment contract — Phase 5

Last reconciled: 2026-12-08 against `feat/real-liquidity-terminal`.

This document distinguishes the three storage technologies used by the
repository. They are not interchangeable replicas and no production deployment
is implied by their presence in source control.

## Responsibilities

| Store | Authoritative responsibility | Not responsible for |
| --- | --- | --- |
| Backend SQLite (`MARKET_MIND_DB`) | Market bars and ingestion audit (`market_store.py`), daily research archive, durable agent tasks/leases, worker memory, workspaces, sessions, research checkpoints and benchmark records | Browser-side state or Cloudflare edge reads |
| Terminal PostgreSQL (`DATABASE_URL`) | Optional Next.js terminal snapshot schema in `landing-pages/motion-ai-3d-terminal/src/db/schema.ts` | FastAPI market history, agent task queue, worker memory or D1 history |
| Cloudflare D1 (`RESEARCH_DB`) | Optional edge projection of caller-supplied historical OHLCV bars for the 3D research strip | Provider ingestion, agent state, daily reports, research memory or backend system-of-record duties |

PostgreSQL remains optional for the 3D terminal. The FastAPI backend does not
use PostgreSQL on this branch. The unmerged PostgreSQL market-store branches are
not part of this architecture and must not be enabled as a partial migration.

## Historical-bar contracts

There are three intentionally different HTTP surfaces:

1. `GET /api/market-data/history` and `GET /api/terminal/bars/history` read the
   backend SQLite store and are used by classic terminal/research workflows.
2. FastAPI `GET/POST /api/terminal/research-bars` is a backend-host contract:
   GET reads SQLite; POST explicitly fetches from a configured provider and
   persists the result. POST requires the existing analyst role.
3. Cloudflare Worker `GET/POST /api/terminal/research-bars` is a separate
   Worker-host contract: GET reads D1; POST requires a caller-supplied `bars`
   array. The Next.js `/api/research-bars` route selects the Worker contract
   only when the approved Worker URL and dedicated token are configured.

The same path on FastAPI and the Worker is therefore not a shared contract.
Clients must use the correct host, parameters and authentication.

### Multi-source semantics

- SQLite stores `(symbol, interval, timestamp, source)` as the candle identity,
  preserving alternate-provider observations for comparison.
- D1 stores one canonical source per `(symbol, interval, timestamp)`. Re-ingesting
  a candle replaces that edge projection and its source. D1 is therefore a
  last-write-wins terminal projection, not a multi-source parity replica.
- Any future cross-store parity requirement must state which source-selection
  rule applies. Silent parity must not be claimed while these keys differ.

All bars must retain provider source, canonical UTC event/retrieval timestamps,
finite valid OHLCV and `status: "historical"`. D1 batches are atomic and read
back after write; SQLite writes retain source-specific provenance.

## Daily intelligence archive

`daily_research_archive` remains in backend SQLite. Each revision stores the
per-market observation plus cycle-level quality, execution and provider-health
context. Reads may include parsed reports only after SHA-256 verification
against the stored content hash. Comparisons select the highest revision per
market, not whichever row happened to be read last.

## Deployment status and boundaries

- Worker source, tests, migration and Wrangler configuration are tracked. The
  committed `wrangler.toml` still uses an owner-supplied D1 database ID.
- No production Worker/D1 deployment, authenticated production GET, authorized
  production POST/read-back or non-zero production row count has been verified.
- No production `DATABASE_URL`, FastAPI backend URL, token, TLS/ingress or
  independent deployment approval is assumed.
- Local/preview evidence is not production evidence. Public deployment requires
  explicit operator approval and the external checks in
  `POST_VALIDATION_READINESS.md`.
- Research-only boundary is unchanged: no broker execution, wallet signing or
  order routing.

## Verification required before a production claim

1. Provision the real D1 database ID and Worker secrets without printing them.
2. Apply the committed D1 migration and deploy the Worker.
3. Verify unauthenticated GET is rejected and authenticated GET has the
   documented empty/provenance semantics.
4. POST one known historical fixture, read it back, and verify D1 row count and
   canonical timestamps/source.
5. Configure the exact approved Worker hostname and token in the 3D terminal.
6. Run browser and API checks against the actual protected preview, then repeat
   against production only after approval.
7. Record URL, timestamp, schema/row counts and outcomes without recording
   secrets. `available:false` proves only an empty scoped read, not global zero
   rows.