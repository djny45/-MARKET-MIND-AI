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
`/api/research-bars` proxy. Read-only requests call the FastAPI endpoint
`GET /api/terminal/bars/history`; an explicit refresh calls
`POST /api/terminal/research-bars`. Both use the existing
`four_market_bars.ingest_bars` provider adapters and `market_store`
persistence. The proxy never reads a Vercel-local SQLite file.

The backend deployment must provide:
- A persistent writable SQLite volume configured with `MARKET_MIND_DB`.
- The backend API base URL as `MARKET_MIND_HISTORY_API_URL` (or
  `MARKET_MIND_API_URL` only when that URL points to FastAPI).
- `API_AUTH_REQUIRED=true` and a server-only `API_AUTH_TOKEN` of at least
  32 characters; the terminal server uses the matching
  `MARKET_MIND_API_TOKEN`. Never expose this token to the browser.
- An explicit deployment-level provider policy and rate limiting.

The provider adapters currently return historical research observations:
Yahoo Finance chart bars for US/India, CoinGecko public OHLC for mapped crypto
assets, and ECB daily reference fixings for FX. These are not guaranteed
real-time quotes. CoinGecko's public OHLC response omits volume; normalized
`volume=0` means volume was not supplied and must not be interpreted as a
zero-volume market.

The endpoint returns stored bars with per-bar `source`, `status`,
`timestamp`, and `retrieved_at`. It fetches and stores a bounded batch only
when no history exists or when the operator requests `refresh=true`. Every
record remains `historical`; no LIVE claim is derived from historical
retrieval. A missing database, failed provider, unsupported symbol, or empty
provider response remains explicitly unavailable.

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

The Vercel terminal preview currently has a configured Worker URL for the
allowlisted skill catalogue. That Worker is not the FastAPI historical-bars
service and has no bar-history endpoint. The previous FastAPI preview hostname
was verified unavailable (deployment not found). Therefore the terminal
historical proxy remains unavailable until the dedicated FastAPI backend and
persistent database are deployed and the branch-scoped backend URL/token are
configured.
