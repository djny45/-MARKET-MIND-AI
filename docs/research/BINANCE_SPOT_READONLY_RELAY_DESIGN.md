# Read-only Binance Spot relay — design proposal

## Status and decision
Proposal only. This document does not implement a WebSocket transport, start a worker, change provider authorization, or claim live data. The proposed architecture is a backend-managed public market-data relay, with the terminal consuming a normalized research endpoint.

## Scope
First milestone is limited to Binance Spot public aggregate trades for BTCUSDT, ETHUSDT, and SOLUSDT. It is a market-observation/research feed only. Do not add account streams, API credentials, trading permissions, order routing, wallet signing, brokerage integration, execution, or trade recommendations.

## Architecture
1. A single backend-managed adapter connects to the documented public Spot market-data WebSocket endpoint and subscribes only to the three allowlisted `@aggTrade` streams.
2. The adapter passes each event through the existing Binance Spot aggregate-trade normalizer. Invalid payloads are rejected and counted; they are never converted into synthetic prices.
3. A bounded in-memory latest-event cache is keyed by symbol. Each record preserves provider, stream, symbol, exchange trade ID, exchange trade time, exchange event time, local receive time, decimal price and quantity, and research-only provenance.
4. A read-only API exposes last-event snapshots and per-symbol health. The frontend polls this API and renders explicit states; cached or historical data must never be used to fill a live-feed gap.
5. Feed transport and state management must be isolated behind an adapter interface so tests can use a controlled local WebSocket fixture.

## API proposal
- `GET /api/research/market-feed/status`: adapter state, provider, configured symbols, last connection transition, reconnect count, last disconnect reason, and per-symbol freshness and gap state.
- `GET /api/research/market-feed/trades?symbol=BTCUSDT&limit=...`: bounded recent normalized public trade events, with strict symbol allowlisting and a small maximum limit.
- The existing four-market terminal should consume only a separately agreed quote/status contract. Do not silently map individual trades to OHLC quotes without a defined aggregation interval and completeness metadata.

Each event should retain `source`, `stream`, `symbol`, `exchange_trade_id`, `exchange_trade_time_ms`, `exchange_event_time_ms`, `received_at_ms`, `price`, `quantity`, and explicit `research_only=true` / `execution_enabled=false` markers.

## Lifecycle and resilience
- Expose `disconnected`, `connecting`, `connected`, `reconnecting`, `stale`, `unavailable`, and `stopped` states. Connectivity alone does not prove freshness.
- Heartbeat timeout, server shutdown, subscription rejection, malformed messages and socket closure must update state and reason.
- Reconnect with bounded exponential backoff and jitter; avoid tight retry loops.
- Plan for documented connection lifetime rotation. If overlap cannot be validated, expose the disconnect.
- Deduplicate on `(source, symbol, exchange_trade_id)`; bound retained state and document restart semantics.
- After any disconnect, mark the interval potentially incomplete unless a separately tested backfill mechanism exists.
- Compute freshness from local receive time against a documented threshold. Historical/sample values never substitute for missing live events.

## Security and operational controls
- Public market-data endpoints only; no credentials or private streams.
- Explicit symbol allowlist, message-size bounds, parser validation, rate/connection limits, and bounded queues/cache.
- No user-controlled upstream URL, arbitrary subscription or proxying.
- Keep provider authorization/attestation as an independent gate. Do not set `LIVE` or `authorized` through environment-variable shortcuts or code defaults.
- Review applicable provider terms and redistribution/display rights before public production display. Record the decision and scope; until approved, keep the feed disabled for public display or clearly marked as a non-production integration test.

## Test plan
1. Unit tests for valid/invalid aggregate-trade messages, decimal precision, source timestamps and stable event identity.
2. Lifecycle tests for connect, subscribe acknowledgement, heartbeat timeout, server shutdown, malformed input, socket closure, bounded reconnect and stop.
3. Deduplication tests across reconnects and process restarts according to the chosen persistence policy.
4. Freshness tests proving stale/unavailable states are shown and sample/historical values are never promoted.
5. Controlled local WebSocket integration test; do not make the default CI suite depend on external exchange uptime.
6. Optional manual external smoke test that reports provider, symbol, connection state, event timestamps and receive time. It must not by itself authorize public LIVE display.
7. Frontend tests for loading, disconnected, stale, unavailable, partial-symbol availability and source/time provenance.

## Rollout and acceptance gates
- Gate A: architecture and provider-terms review approved.
- Gate B: adapter and API tests pass with deterministic local fixtures.
- Gate C: deployed backend external smoke test observes recent provider events with source and receive timestamps.
- Gate D: terminal displays the feed and disconnect/stale transitions correctly.
- Gate E: provider display/redistribution authorization and operator attestation are recorded before any production `LIVE` label.
- No deployment, PR merge, or production configuration change is included in this proposal.

## Alternatives considered
- Browser-direct connections: simpler prototype, but each visitor owns connection lifecycle and source-health semantics. Rejected for the centrally governed terminal.
- Backend-managed relay: one controlled adapter with shared health, normalized provenance and bounded resource use. Recommended for a centrally managed research terminal.
