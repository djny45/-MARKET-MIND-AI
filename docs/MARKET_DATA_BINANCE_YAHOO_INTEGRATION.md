# Market-data provider integration brief (Binance + Yahoo Finance)

Status: implementation specification / draft acceptance contract  
Scope: read-only market research. No brokerage, order routing, wallet signing, or trading.

## Provider routing decision

- **Crypto spot:** Binance public market-data endpoints. The current code slice is a REST price snapshot only; it remains HISTORICAL because the endpoint does not supply an exchange event timestamp. A later WebSocket stream must supply the timestamped market-event implementation before any LIVE/DELAYED label can be considered.
- **US equities, Indian equities/indices, and supported index/futures symbols:** Yahoo Finance only as a best-effort source, with actual freshness and session metadata exposed. Do not call it exchange-live by default.
- **Gold, silver and crude:** Yahoo Finance quote/history only where symbol mapping, venue, contract identity, currency and unit are verified. Yahoo COMEX quotes can be delayed; expose the provider's delay rather than hiding it.
- **FX:** retain ECB reference rates as historical/reference observations; do not present daily ECB fixes as streaming FX.
- **MCX:** remain unavailable until an exact MCX contract-month identifier and authorised provider/redistribution terms are verified. Never convert COMEX/WTI prices into MCX prices using guessed FX, contract sizes or unit conversions.

## Repository findings (verified from main at time of review)

- `backend/app/provider_adapters.py` has a normalised quote contract and adapters for Yahoo US, Yahoo India, ECB FX, CoinGecko crypto and SiftingIO commodity quotes.
- Crypto currently routes through `CoinGeckoCryptoAdapter` and `ADAPTERS["crypto"]`; Binance is not yet integrated in this quote registry.
- `MarketQuote` in `backend/app/market_quotes.py` already carries source, event timestamp, retrieval timestamp, status, quote type, units/benchmark, staleness and attestation validation.
- `MARKET_MIND_ATTESTED_DATA_SOURCES` is the operator attestation gate.
- `backend/app/four_market_terminal.py` builds a five-market quote board from the instrument master and reports unavailable/stale states.
- Separately, `landing-pages/motion-ai-3d-terminal/src/lib/engine.ts` seeds and advances demo instrument prices with generated random shocks. `/api/market` in that frontend package labels its output as database simulation or synthetic demo. This path is not connected to the backend's verified quote board.
- PR #120 adds historical research collectors/bridges; it does not establish exchange-live streaming for the old 3D terminal.
- Issue #145 tracks replacing the old 3D terminal's random price animation with source-attributed observations.

## Required implementation work

### 1. Binance crypto adapter

- Add a dedicated `BinanceCryptoAdapter` to `backend/app/provider_adapters.py` and route `ADAPTERS["crypto"]` to it.
- Public, read-only market-data only; no API key required for public spot data. Use a market-data-only REST host where supported and the official public market WebSocket stream.
- Explicit symbol allow-list/mapping (initially BTCUSDT, ETHUSDT, SOLUSDT); don't silently map every `USD` quote to literal USD. Binance spot pairs use quote assets such as USDT; return currency/quote asset as USDT unless a verified USD market exists.
- Bootstrap with REST ticker/trade data, then consume WebSocket trade/ticker events. Keep event timestamp and received_at separate.
- Validate exchange symbol, positive finite price, event timestamp, and staleness. A WebSocket disconnect must transition to stale/unavailable; never carry forward as fresh.
- Rate-limit REST, reconnect with bounded backoff, and expose connection health. No private/user-data streams or signed endpoints.
- Only label LIVE after provider terms/licensing review and operator attestation of `binance-public-crypto`. Until then return HISTORICAL/UNAVAILABLE according to the observation; do not overstate it.

### 2. Yahoo quote/history adapter

- Separate **quote snapshots** from **historical OHLCV bars** in the data model/API.
- Capture provider-returned `regular_market_source`, `exchange_delay_minutes`, `market_state`, `price_time_ms`, `market_time_ms`, session, and warnings where available.
- For a quote whose source is explicitly delayed, label DELAYED only after source attestation; otherwise retain HISTORICAL/UNAVAILABLE as policy dictates.
- Preserve the true Yahoo instrument identity, exchange, quote currency, contract month and price unit. Never map continuous futures into dated contracts or MCX instruments.
- The existing Yahoo chart-bars adapter is historical-only. Don't reinterpret its last daily close as a live quote.
- Reject or correctly aggregate unsupported timeframes; never label 1h bars as 4h.

### 3. One bridge into the 3D terminal

- Replace the random price advancement path for visible prices in `landing-pages/motion-ai-3d-terminal/src/lib/engine.ts` with a server-supplied quote snapshot, while leaving agent animation/status visuals independent from the market-price truth.
- Extend the instrument view with `source`, `status`, `eventTimestamp`, `retrievedAt`, `ageSeconds`, `stale`, `priceUnit`, and `reason`.
- Update `/api/market` to return the verified quote bridge payload. Demo/synthetic data may remain behind an explicit demo mode, prominently labelled SYNTHETIC; never mix it with the live board.
- When no supported quote exists, show UNAVAILABLE and no price. Do not show seeded basePrice as a market observation.
- Retain the 3D terminal layout and all research-only boundaries.

### 4. Tests / acceptance gates

- Binance REST bootstrap maps supported symbols and quote assets correctly.
- WebSocket update advances event timestamp/price; duplicate/out-of-order events are handled deterministically.
- Disconnect, timeout, malformed payload, 429, stale timestamp and symbol mismatch become stale/unavailable without a fake fallback.
- Attestation controls LIVE/DELAYED labels; tests reject un-attested live claims.
- Yahoo delayed-vs-real-time metadata is preserved; stale warnings and inconsistent reference prices are not suppressed.
- Currency, venue, contract-month and price-unit mismatches are rejected, especially COMEX vs MCX.
- Frontend no longer advances displayed market prices through random shock/reversion.
- Demo mode remains explicitly SYNTHETIC; production mode never silently falls back to demo.
- Run full backend tests, frontend typecheck/build, browser tests, and deployment configuration checks; record exact commit SHA and CI result.

## Non-goals

- No trading execution, orders, wallets, exchange account access, or signing.
- No claims that Yahoo is universally live or that Binance supplies metal/equity/FX prices.
- No fabricated MCX conversion, no random price changes presented as market prices.
- No public deployment until the repository's licensing, attestation, CI and deployment gates pass.
