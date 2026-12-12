# Binance Spot public trade feed

This is a read-only market-data adapter for Binance Spot `@aggTrade` combined streams.

## Configuration

- `BINANCE_PUBLIC_FEED_ENABLED=true` enables the background feed.
- `BINANCE_PUBLIC_FEED_SYMBOLS=BTCUSDT,ETHUSDT` selects 1–20 uppercase Spot symbols.
- No API key, account credential, wallet, broker, or order endpoint is used.

The Docker Compose research backend enables the public feed by default. Direct local
runs remain opt-in unless the environment variable is set.

## Runtime contract

- Source: `binance_spot_public_aggTrade`
- Stream: `wss://stream.binance.com:9443/stream?streams=...`
- In-memory ring buffer: at most 2,000 trades per configured symbol.
- Reconnect: exponential backoff, capped at 30 seconds; WebSocket ping/pong enabled.
- Freshness: `live` only while the socket is connected and an exchange event arrived
  within 15 seconds. Buffered rows without a fresh connection are `stale`; no rows
  are `unavailable`.
- Feed data is process-local and is not persisted to market bars.
- This adapter does not provide Level-2 order-book data. Depth requires a separately
  synchronized snapshot/update-ID implementation.

## API

- `GET /api/research/orderflow/live/status`
- `GET /api/research/orderflow/live?symbol=BTCUSDT&limit=200`

The live endpoint returns actual normalized exchange prints with source timestamps,
event timestamps, trade IDs and buyer-maker-derived aggressor side. It never substitutes
fixtures. If the feed is disabled or stale, the response explicitly reports that state.

## Boundaries

Market-data research only. No authenticated account stream, order routing, portfolio
actions, broker execution, or investment recommendation. The public stream must not be
represented as a consolidated quote for all venues.
