# Smart Money Concepts — research integration

## Provenance
This feature is an original, dependency-light implementation inspired by the documented feature vocabulary of the MIT-licensed upstream project:
https://github.com/joshyattridge/smart-money-concepts

No upstream code was copied. The first implementation is limited to confirmed swing highs/lows, close-based BOS/CHoCH events, and three-bar fair-value gaps.

## Application integration
- Module: `backend/app/market_structure.py`
- Tests: `backend/tests/test_market_structure.py`
- Public function: `analyze_market_structure(high, low, close, swing_length=3)`
- Input: chronological, equal-length high/low/close arrays.
- Output: swing levels with both pivot index and confirmation index, close-based structure events, and three-bar FVG observations.

## No-lookahead rule
A swing pivot is not emitted until `swing_length` bars to its right have closed. Its `confirmed_at` value makes the delay explicit. BOS/CHoCH events are only evaluated after the related pivot is confirmed. FVGs are recorded on the close of the third candle, not earlier.

## Limitations
- This is a focused research implementation, not a complete port of Smart Money Concepts.
- It does not estimate institutional intent, hidden orders, or actual order flow.
- Order blocks, liquidity pools/sweeps, premium/discount zones and multi-timeframe logic are not included.
- The results are descriptive features, not forecasts or trade recommendations.

## Safety
`research_only: true`; `broker_execution: false`. No broker API, wallet access, order routing, signing or live execution is introduced.

## Terminal historical OHLCV bridge

The 3D terminal reads Market Structure inputs from the server-side
`/api/research-bars` proxy. The proxy reads stored OHLCV observations from the
approved Cloudflare Worker at `MARKET_MIND_HISTORY_API_URL`; `GET` is a
read-only D1 read and `POST` is an explicit operator-authorized ingestion call.
The terminal does **not** call a FastAPI history route and does **not** read a
Vercel-local SQLite file. `POST /api/research-bars` accepts a JSON `bars` array
and forwards it to the Worker; ordinary page loads never call it. A Worker POST
without a `bars` array is rejected with HTTP 400. `MARKET_MIND_API_TOKEN` remains the FastAPI backend
credential for `/api/backend`, `/api/five-market`, `/api/skills` and
`/api/research/market-structure`; D1 reads use the separate
`MARKET_MIND_HISTORY_API_TOKEN`.

The deployment must provide:
- `MARKET_MIND_HISTORY_API_URL`: the approved HTTPS Worker origin only.
- `MARKET_MIND_HISTORY_API_TOKEN`: server-side bearer token matching the Worker
  `API_TOKEN` secret. Never expose it to browser code.
- `MARKET_MIND_INGEST_TOKEN`: a separate server-only operator token required by
  the terminal's `POST /api/research-bars`. Keep unset until ingestion is
  intentionally enabled. The destination Worker also enforces its own token.
- `DATABASE_URL`: terminal PostgreSQL/Drizzle state, distinct from D1.
- A deployment-level provider policy, rate limit and reviewed ingestion gate.

Observations stored by the external D1 population path carry historical
research-provider semantics: Yahoo Finance chart bars for US/India, CoinGecko
public OHLC for mapped crypto assets, and ECB daily reference fixings for FX.
Those providers are not guaranteed real-time quotes. No D1 writer is tracked
in this repository; local `backend/app/four_market_bars.py` persists to SQLite
via `market_store` and is not the D1 population path. CoinGecko OHLC omits
volume; normalized `volume=0` means the field was not supplied, not a
zero-volume market. No production D1 row count or ingestion result is asserted
by this repository.

Each bar must carry provider `source`, event timestamp, `retrieved_at`, finite
OHLCV, valid OHLC bounds, and `status: "historical"`. The client enforces a
500-row-per-symbol bound, preserves provenance, rejects malformed elements,
and reports unavailable data instead of substituting values. A successful
empty D1 read returns `available:false` with `upstreamFailure:false`; only
Worker request failures return HTTP 502 from the ingestion route.

## Provider coverage and limits

- Crypto mappings include BTC, ETH, SOL and BNB against CoinGecko public OHLC.
- US and India instruments use the Yahoo Finance chart adapter. Yahoo access
  is best-effort and subject to provider availability and applicable terms.
- ECB supports daily EUR-based reference fixings only; intraday FX is rejected.
- Commodities coverage must be verified instrument by instrument; no provider
  should be inferred merely from an instrument appearing in the reference
  catalogue.
- Four-hour Yahoo handling still requires genuine aggregation of aligned
  one-hour bars; the adapter's current limitation must not be presented as
  verified 4h data.

## Deployment status

Worker source, Wrangler configuration, the `research_ohlcv_bars` migration and
13 contract tests are tracked on `feat/real-liquidity-terminal`. The committed
`wrangler.toml` still requires an owner-supplied D1 database ID. No production
D1 binding, authenticated GET, authorized POST/read-back or non-zero row count
is verified. The terminal remains fail-closed until an approved Worker is
configured. The prior FastAPI/SQLite history contract is not the D1 bridge; do
not configure `MARKET_MIND_RESEARCH_DB` for the terminal. A successful
authenticated GET with matching symbol/interval and valid bars proves a
readable observation for that scope; `available:false` proves an empty read for
that scope; it does not prove the whole table is empty. Ingestion is verified
only after an authorized POST followed by a GET that reads back the persisted
records.
