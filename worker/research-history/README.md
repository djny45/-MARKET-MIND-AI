# Cloudflare historical-research Worker

This directory contains the missing deployable Cloudflare Worker and D1 schema
for the PR #180 terminal history contract. It is research-only:

- `GET /api/terminal/research-bars` reads stored historical OHLCV observations.
- `POST /api/terminal/research-bars` ingests caller-supplied historical bars.
- No live quote claim, signal, forecast, broker execution, wallet access or
  order routing is implemented.
- No sample prices are inserted by the migration.

## Endpoints

Query parameters for both methods:

- `symbol`: uppercase ticker or slash pair, e.g. `BTCUSD` or `EUR/USD`
- `interval`: one of `15m`, `1h`, `4h`, `1d`; defaults to `4h` when omitted
  (this also determines the series written by POST)
- `limit`: 1–500, default 500

All requests require:

```text
Authorization: Bearer <Worker API_TOKEN>
```

`POST` requires a JSON body:

```json
{
  "bars": [
    {
      "timestamp": "2026-12-04T08:00:00.000Z",
      "retrieved_at": "2026-12-04T08:05:00.000Z",
      "open": 100,
      "high": 110,
      "low": 95,
      "close": 105,
      "volume": 1234,
      "source": "approved-provider-id",
      "status": "historical"
    }
  ]
}
```

The example values above document the shape only; they are not market data.
POST ingestion requires the comma-separated `ALLOWED_INGESTION_SOURCES` Worker
variable to contain the bar's exact canonical source ID. When it is unset or
blank, ingestion fails closed. Configure it in production so authenticated
callers cannot invent provider provenance merely by supplying a source string.
Reads are not filtered by this ingestion allowlist.
Timestamps are normalized to canonical UTC (`toISOString()`), and one source is
stored per `(symbol, interval, timestamp)`. Re-ingesting the same candle updates
that row; different providers cannot create duplicate candles. Each POST batch
is executed as one D1 transaction.

## Local validation

Requires Node.js 22.13 or newer (for the unflagged `node:sqlite` test harness).

```bash
npm ci
npm test
npm run typecheck
```

The test suite uses an in-memory SQLite D1 stub. It verifies:

- migration columns and CHECK constraints (including rejection of
  non-canonical timestamps and non-finite OHLCV)
- approved intervals and symbol pattern
- bearer-token rejection before any D1 access
- parameter validation
- explicit empty reads
- POST write followed by GET read-back
- canonical UTC timestamp normalization
- one-row-per-source-per-candle upsert behavior (different providers retained)
- malformed-bar rejection with no rows written
- direct D1 rows that fail provenance validation are withheld
- atomic batch rollback on a failed write
- missing/oversized payload rejection
- single-symbol ingestion (no duplication across instruments)
- default 4h interval for POST and GET
- wrong path and method handling

## Owner deployment steps

1. `wrangler.toml` is configured with the owner-supplied D1 database
   `marketmindai` (`binding = "RESEARCH_DB"`). Confirm it with
   `npx --no-install wrangler d1 info marketmindai` after Wrangler
   authentication. Do not confuse the database UUID with the Cloudflare
   Account ID.
2. Create the Worker `API_TOKEN` secret:

   ```bash
   npx wrangler secret put API_TOKEN
   ```

   Set the Vercel variable `MARKET_MIND_HISTORY_API_TOKEN` to the same value,
   but never print or commit either value.

   Before enabling POST ingestion, also configure the approved canonical
   source IDs (for example through Wrangler secret/var management):

   ```bash
   npx wrangler secret put ALLOWED_INGESTION_SOURCES
   ```

   Ingestion remains disabled while this variable is unset or blank.

3. Apply the migration locally first:

   ```bash
   npx wrangler d1 migrations apply RESEARCH_DB --local
   ```

4. Deploy after owner approval (the lockfile-pinned `wrangler` is used):

   ```bash
   npx --no-install wrangler d1 migrations apply RESEARCH_DB --remote
   npx --no-install wrangler deploy --config wrangler.toml
   ```

5. Verify an authenticated GET and then perform one authorized POST followed by
   a GET read-back. Only matching persisted rows prove ingestion.

`MARKET_MIND_INGEST_TOKEN` belongs to the Vercel terminal route, not this
Worker; the Worker validates the independent `API_TOKEN` secret.
