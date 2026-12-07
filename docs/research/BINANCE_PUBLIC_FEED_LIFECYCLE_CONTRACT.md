# Binance public feed lifecycle contract

## Status

Design contract only. This document does not add a WebSocket client, start a
background task, or claim that any exchange feed is connected.

## Scope

Define the boundary between the already-tested `aggTrade` normalizer and a
future read-only transport adapter. Keep all output in the market-research
domain. No account streams, credentials, trading permissions, broker actions,
wallet signing, order routing, or execution.

## Connection lifecycle

A future adapter must:

1. Connect only to a documented public market-data endpoint and subscribe
   only to explicitly configured public symbols and streams.
2. Track connection state as `disconnected`, `connecting`, `connected`,
   `reconnecting`, or `stopped`; never infer connectivity from cached data.
3. Respond to protocol ping frames with the required pong payload. Do not
   replace protocol-level ping/pong with application-level JSON messages.
4. Treat the documented 24-hour connection lifetime as a planned rotation:
   establish and validate a replacement connection before retiring the old
   one, or expose a disconnected interval if safe handover is not possible.
5. Treat server-shutdown notices, socket close, subscription rejection,
   malformed messages, and heartbeat timeout as explicit state transitions.
6. Reconnect with bounded exponential backoff and jitter. Cap attempts and
   surface a terminal unavailable state rather than retrying indefinitely at
   high frequency.

## Event processing and idempotency

- Parse each payload with the existing normalizer before it enters research
  calculations.
- Use `(source, symbol, exchange_trade_id)` as the stable event identity for
  aggregate trades.
- Persist or otherwise maintain bounded deduplication state across reconnects
  and process restarts before claiming replay protection.
- Preserve both exchange trade time and event time. Record local receive time
  separately in the future transport envelope; never overwrite exchange time.
- Reject malformed events without converting them into synthetic prices or
  inferring aggressor side from candles.
- A reconnect is not proof that missed events were recovered. Until a
  separately verified backfill procedure exists, mark the stream as
  potentially incomplete after every disconnect.

## Freshness and provenance

Every future feed status response should expose:

- provider and stream name;
- configured symbol;
- connection state;
- last exchange trade timestamp;
- last event timestamp;
- last local receive timestamp;
- age of the latest received event;
- reconnect count and last disconnect reason;
- whether a detected gap or unverified interval exists.

Freshness must be computed from local receive time and a documented threshold.
A feed with no recent event is `stale`, not `live`. A feed with no successful
connection is `unavailable`. Historical or sample inputs must remain
separately labelled and must never fill a live-feed gap.

## Level-2 boundary

This contract does not implement Level-2 order-book synchronization. A future
depth adapter must independently implement snapshot acquisition, buffered
update application, update-ID continuity checks, and full resynchronization
after a sequence gap. Do not publish depth-derived metrics from a book whose
sequence integrity is unknown.

## Operational limits

Follow the current Binance public Spot WebSocket documentation for connection
lifetime, ping/pong behaviour, message-rate limits, stream-count limits, and
market-data-only endpoints. Revalidate those limits before implementation.

## Acceptance criteria for a future adapter

- Unit tests for every lifecycle transition and reconnect policy.
- Tests for heartbeat timeout, server shutdown, and planned 24-hour rotation.
- Tests for duplicates across reconnect boundaries and persisted restart
  boundaries.
- Tests proving stale/unavailable states remain visible after connection loss.
- Tests proving missing intervals are not silently represented as complete.
- Integration test against a controlled local WebSocket fixture.
- A separate opt-in external smoke test that reports the provider, symbol,
  timestamps, and observed connection state without publishing an unverified
  quote as production live data.

## Official references

- Binance Spot WebSocket Streams:
  https://developers.binance.com/en/docs/products/spot/web-socket-streams
- Binance Spot WebSocket Market Streams:
  https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/ws-streams/~
