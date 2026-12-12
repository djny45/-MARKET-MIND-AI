# Market Lab-inspired Smart Money Calculation Contract

## Status

Implementation specification for a deterministic, historical, research-only calculation layer. This document does not claim that a live feed, broker integration, or trading execution exists.

## Existing boundaries to reuse

- Use the existing normalized OHLCV/history models and ingestion adapters as the sole input boundary.
- Keep provider acquisition, calculation, and frontend presentation independently testable.
- Preserve source, event timestamp, retrieval timestamp, status, interval, instrument and quality metadata.
- A missing, stale, synthetic, or unavailable observation must never be upgraded to LIVE by the calculation layer.
- Reuse existing deterministic indicator and volume/liquidity utilities where their definitions match the requested metric. Do not duplicate providers or calculations without a measured gap.
- Keep the current Cloudflare/Vercel deployment topology. This design does not introduce a local-only server.

## Inputs

A calculation request must carry:
- canonical instrument identifier and market group;
- interval and ordered OHLCV bars (oldest first);
- source and data-status provenance;
- retrieval timestamp and event-time range;
- quality-validation result and warnings;
- calculation method version and explicit parameters.

Reject empty histories, non-finite values, duplicate or out-of-order timestamps, invalid OHLC relationships, negative volume, mixed intervals, and timezone-naive timestamps. Missing intervals must be represented as gaps; do not silently forward-fill or interpolate.

## Calculation outputs

Each result is descriptive research, not a forecast, recommendation, or trading signal. It should include:
- method identifier and semantic version;
- exact input window and input fingerprint;
- source/status/provenance inherited from the input;
- explicit parameters and calculation timestamp;
- calculated observations with bar timestamps;
- unavailable/insufficient-data status when prerequisites are absent;
- caveats and metric-specific methodology.

## Smart Money feature definitions to implement and test

1. Swing pivots: symmetric left/right window; a pivot is only confirmed after the right-hand window closes. No look-ahead in historical output.
2. BOS / CHoCH: define trend state and close-based structural break rules explicitly; distinguish wick sweeps from close-confirmed breaks.
3. Fair Value Gap: three-candle gap definitions; bullish when candle 3 low exceeds candle 1 high, bearish when candle 3 high is below candle 1 low. Record bounds, direction, formation time and mitigation state.
4. Order blocks: define the qualifying opposite candle search window and the structure-break event that validates it. Never infer an order block without its confirming event.
5. Liquidity sweeps: detect a breach of a previously confirmed level followed by the defined reclaim condition; distinguish from a confirmed breakout.
6. VWAP: session-scoped cumulative typical-price × volume divided by cumulative volume. Session calendar/timezone must be an explicit input.
7. Volume-at-price: label existing typical-price-per-bar estimates as OHLCV approximations, not order-book depth or trade-level volume profile.

## Test matrix

- fixed fixtures with hand-calculated expected values;
- earliest/latest valid pivots and unconfirmed right-edge pivots;
- equal highs/lows and tie-breaking policy;
- bullish/bearish FVG and exact boundary equality;
- BOS versus CHoCH state transitions;
- order-block search-window limits and absent qualifying candle;
- wick-only sweep, reclaim, and non-reclaim cases;
- session VWAP reset and zero-volume sessions;
- missing bars, duplicate timestamps, out-of-order bars and timezone boundaries;
- output provenance propagation and unchanged input fingerprint;
- deterministic repeated runs and method-version changes.

## Acceptance gates

- Calculation functions perform no network I/O and do not read secrets.
- No broker, order-routing, wallet, or execution pathway is added.
- No output is labelled LIVE or DELAYED by the analytics layer.
- Insufficient data returns an explicit unavailable result rather than fabricated values.
- Backend unit tests and API schema tests pass before frontend integration.
- Browser verification must confirm the UI renders the provider/status labels and calculation caveats accurately.
