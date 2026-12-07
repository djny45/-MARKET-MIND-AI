# Binance Spot public trade normalizer

## Scope

This module is a pure parser for Binance Spot public `@aggTrade` events. It
does not establish a WebSocket connection, request credentials, subscribe to
account/user streams, submit orders, or create broker execution functionality.

## Source contract

The source is Binance's official Spot WebSocket aggregate trade event:

- Stream: `<symbol>@aggTrade`
- Endpoint family: `wss://stream.binance.com:9443`
- `p` / `q`: price and quantity (decimal strings)
- `T`: trade timestamp in Unix milliseconds
- `E`: event timestamp in Unix milliseconds
- `a`: aggregate trade ID
- `m`: whether the buyer is the market maker

The aggressor side mapping is deliberately explicit:

- `m=true`: buyer is maker, so seller is taker/aggressor (`sell`)
- `m=false`: buyer is taker/aggressor (`buy`)

This is not inferred from price movement or OHLC candles.

## Internal output

`normalize_binance_spot_agg_trade` returns the existing footprint input fields
(`timestamp`, `price`, `quantity`, `aggressor_side`) plus source provenance,
symbol, exchange trade ID, event timestamp and research-only flags.

`normalize_binance_spot_agg_trade_batch` validates all events as one batch and
rejects duplicate aggregate trade IDs within the same symbol/batch.

## Important limitations

- This is a normalizer only; it does not mean a live feed is connected.
- It does not retain events, deduplicate across reconnects, or manage replay.
- It does not build Level-2 books; depth requires its own snapshot/update-ID
  synchronization and resynchronization logic.
- A successful parse does not establish exchange uptime, completeness or
  freshness. A future transport layer must expose disconnect/stale states and
  retain source timestamps.
- Research use only. No brokerage, account credentials, wallet signing, order
  routing or order execution.

## References

- Binance Spot WebSocket Market Streams:
  https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/ws-streams/~
- Binance Spot WebSocket Streams and local order-book synchronization:
  https://developers.binance.com/en/docs/products/spot/web-socket-streams.md
