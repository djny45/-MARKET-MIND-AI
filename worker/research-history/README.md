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
- `interval`: one of `15m`, `1h`, `4h`, `1d`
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

## Local validation

```bash
npm ci
npm test
npm run typecheck
```

The test suite uses an in-memory SQLite D1 stub. It verifies:

- migration columns
- approved intervals and symbol pattern
- bearer-token rejection before any D1 access
- parameter validation
- empty reads
- POST write followed by GET read-back
- malformed-bar rejection with no rows written
- missing/oversized payload rejection
- wrong path and method handling

## Owner deployment steps

1. Replace `OWNER_SUPPLIED_D1_DATABASE_ID` in `wrangler.toml` with the real D1 ID.
2. Create the Worker `API_TOKEN` secret:

   ```bash
   npx wrangler secret put API_TOKEN
   ```

   Set the Vercel variable `MARKET_MIND_HISTORY_API_TOKEN` to the same value,
   but never print or commit either value.

3. Apply the migration locally first:

   ```bash
   npx wrangler d1 migrations apply RESEARCH_DB --local
   ```

4. Deploy after owner approval:

   ```bash
   npx wrangler d1 migrations apply RESEARCH_DB --remote
   npx wrangler deploy --config wrangler.toml
   ```

5. Verify an authenticated GET and then perform one authorized POST followed by
   a GET read-back. Only matching persisted rows prove ingestion.

`MARKET_MIND_INGEST_TOKEN` belongs to the Vercel terminal route, not this
Worker; the Worker validates the independent `API_TOKEN` secret.
