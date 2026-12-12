# Binance public crypto snapshot adapter

Status: implementation note for the first provider slice.

## Important semantics

The adapter uses Binance Spot's public 24-hour ticker REST endpoint. Its `closeTime` is the close time of the rolling 24-hour statistics window, **not** the timestamp of the most recent trade. It is therefore not a valid event timestamp for a last-trade quote.

Before merging this adapter:
- Use `/api/v3/ticker/price` for a price-only snapshot only if there is an independently valid timestamp policy; otherwise mark the observation HISTORICAL/indicative or omit it.
- Prefer `/api/v3/ticker` (book ticker) only for bid/ask and a retrieval-time snapshot, but do not invent an exchange event timestamp.
- For actual market-event time, use a public `<symbol>@trade` or `<symbol>@ticker` stream. Parse the event's documented event/trade time field and validate monotonicity, timestamp age and symbol.
- Treat REST bootstrap as snapshot time (retrieved_at), not as a trade event. After WS has been connected, track connection health and last event time; disconnect => stale/unavailable.
- The current adapter's `lastPrice` + `closeTime` mapping must not be exposed as `last_trade`.

Keep USD aliases mapped to USDT only with currency "USDT" displayed. USDT is not literal USD. This adapter remains read-only; no account or order endpoints.
