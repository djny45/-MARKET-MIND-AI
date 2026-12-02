# Order-Flow Research Foundation

## Status and scope

This document defines an original, read-only order-flow research subsystem for MARKET-MIND-AI. It is inspired by publicly described order-flow concepts (footprint clusters, bid/ask delta, volume profile, TPO, open interest, CVD, DOM, tape and replay). It does not copy Exocharts source code, private APIs, proprietary heuristics, templates or rendering assets.

No broker connectivity, trading instructions, order routing, wallet signing or order execution is in scope.

## Current repository baseline

At the inspected base commit `dae6b5a1192815175fb3d02e3bc2b4321fa99d3d`:

- `MarketQuote` preserves instrument identity, source, event timestamp and retrieval timestamp and enforces provider-attested LIVE/DELAYED status.
- The crypto adapter is a CoinGecko public spot snapshot adapter. Its declared limitations explicitly include no bid/ask, depth or trade classification.
- The shared market-bar contract contains OHLCV bars, not individual trade prints or historical order-book events.
- Consequently, current data cannot support genuine historical bid/ask footprint, exchange-aggressor CVD, DOM history, tape replay or liquidity heatmaps. These must be reported as unavailable until the required event feeds are integrated.

## Data contracts

Keep order-flow event data separate from the existing normalized quote and OHLCV bar contracts.

### Trade event

Required fields:
- `event_id`: stable provider event/trade identifier when supplied.
- `provider`, `venue`, `instrument_id`, `provider_symbol`.
- `event_time`: timezone-aware exchange/provider event timestamp.
- `received_at`: timezone-aware ingestion timestamp.
- `price`, `quantity`: finite positive numeric values.
- `aggressor_side`: `BUY`, `SELL`, or `UNKNOWN`; never infer from candle direction.
- `source_sequence`: provider sequence/trade ID when available.
- `raw_payload_hash`: optional integrity/provenance field; do not persist secrets.

### Order-book event

Required fields:
- Same provider, venue, instrument, event/receive timestamp and source sequence provenance.
- `side`: `BID` or `ASK`.
- `price`: finite positive numeric value.
- `quantity`: finite nonnegative numeric value; zero may represent level removal.
- `depth_snapshot_id` / sequence linkage and snapshot-versus-update marker.
- Explicit gap detection: sequence discontinuities invalidate continuous-book reconstruction until a fresh snapshot is received.

### Data integrity

- Preserve raw provider identity and source timestamps before normalization.
- Deduplicate by provider/venue/instrument plus stable event identifier or sequence; do not claim durable exactly-once without a persistent uniqueness constraint.
- Handle out-of-order events with a bounded lateness policy and mark corrections/gaps.
- Keep event time separate from receive time and expose both to consumers.
- Never synthesize missing aggressor side, book depth, trade prints, open interest or liquidation events.
- Store provider terms/entitlements and approved use in the provider registry before enabling any feed.
- Keep credentials server-side and out of logs, fixtures and exports.

## Analytics definitions

1. **Footprint**: aggregate trade quantity by bar and price bucket, split by provider-reported aggressor side. If side is unknown, display an unknown bucket; do not classify it as bid/ask.
2. **Delta**: buy-aggressor quantity minus sell-aggressor quantity, with unknown-side quantity excluded and reported.
3. **CVD**: cumulative sum of validated delta over a declared session/window. Reset policy and session timezone must be explicit.
4. **Volume Profile**: quantity aggregated by price bucket for a declared instrument/session/window. POC is the bucket with maximum volume. VAH/VAL use a documented deterministic value-area expansion algorithm and configured target fraction (default may be 68%, explicitly configurable).
5. **Imbalance**: compare ask-side and bid-side volume at adjacent price levels using a configurable ratio. Suppress division-by-zero artefacts and label the ratio/threshold.
6. **TPO**: count declared time brackets in which each price bucket traded; document bracket duration, session boundaries and timezone.
7. **Open Interest**: ingest from a separately identified provider instrument/feed; preserve unit, contract identity, event timestamp and update cadence. Do not derive exact OI from price/volume alone.
8. **DOM / liquidity heatmap**: reconstruct only from complete, sequenced depth snapshots and updates. Mark gaps and reset on invalid sequence continuity.
9. **Tape / replay**: replay only stored, ordered source trade events. Display missing intervals and source limitations.
10. **Liquidations / net positioning**: display only when an explicit provider supplies the events/series and the methodology is documented. Do not infer individual trader positions.

## Initial implementation sequence

### Phase A — capability and data-contract foundation
- Add provider capability metadata for trade stream, aggressor side, depth snapshots, incremental depth, OI, liquidation events, history and retention.
- Introduce validated immutable trade/depth event schemas in a dedicated order-flow module.
- Add unit tests for timestamps, invalid numeric values, unknown side, duplicate IDs, out-of-order sequences, book gaps and instrument identity.
- Keep this phase independent of provider network calls.

### Phase B — first analytics from supported trade feeds
- Add a provider adapter only after confirming public/contractual access, rate limits, historical depth and display rights.
- Implement deterministic footprint, delta, CVD and volume-profile aggregations.
- Add fixtures from synthetic test data clearly marked as fixtures, never as live-market evidence.
- Add reproducible expected-output tests and event-time boundary tests.

### Phase C — depth and replay
- Add snapshot/update sequencing, gap recovery, bounded persistence and replay.
- Implement DOM and liquidity heatmap only when provider data is sufficient.
- Validate continuity and missing intervals before labeling a book view complete.

### Phase D — terminal and research agents
- Expose read-only API endpoints with provider, venue, instrument, event time, receive time, status, coverage interval and quality flags.
- Build interactive footprint/profile/CVD/TPO views in the terminal.
- Research agents may summarize measured features but must include provenance and limitations; no generated trade instructions or execution actions.

## Proposed module layout

```text
backend/app/orderflow/
  __init__.py
  events.py
  capabilities.py
  ingestion.py
  storage.py
  aggregation.py
  footprint.py
  delta.py
  cvd.py
  volume_profile.py
  tpo.py
  order_book.py
  replay.py
backend/tests/orderflow/
  test_events.py
  test_ingestion.py
  test_footprint.py
  test_delta_cvd.py
  test_volume_profile.py
  test_order_book.py
  test_replay.py
frontend/src/orderflow/
  FootprintChart.tsx
  VolumeProfile.tsx
  CvdPanel.tsx
  TpoProfile.tsx
  OrderFlowStatus.tsx
```

## Acceptance gates

- Trade events require stable instrument identity, source, event time, receive time, positive price/quantity and explicit aggressor-side semantics.
- Unknown aggressor side remains unknown and is excluded from signed delta.
- Duplicates, out-of-order events and sequence gaps are observable and tested.
- OHLCV snapshots alone cannot populate footprint, tape or DOM.
- Depth analytics require snapshot plus contiguous update history.
- Open interest and liquidation values require explicit source series.
- All derived metrics include calculation window, bucket size, timezone/session policy, provider coverage and data-quality flags.
- UI distinguishes LIVE, DELAYED, HISTORICAL, SYNTHETIC fixture and UNAVAILABLE states. A fixture can never be shown as a live quote.
- Research-only boundary is covered by tests; no order-execution endpoints or credentials are introduced.
- No feature is marked complete until tests run against the active branch and the deployed UI is independently verified.

## n8n / Samautomation workflow boundary

The existing five-market monitor remains inactive. It may monitor the read-only research API only after the workflow's HTTP Request and Code nodes have a reviewed, least-privilege authoring/runtime policy. Structural validation, node allowlisting, disposable-runtime tests and human review are distinct gates. Do not widen the AI-authored workflow allowlist or activate the monitor merely because repository CI passes.

## Evidence labels

Use these labels in project reports:
- **Implemented**: code is present on the named commit.
- **Unit-tested**: relevant automated tests passed on that commit.
- **Runtime-verified**: exercised in a disposable compatible runtime with recorded fixture/output.
- **Provider-verified**: data contract, permissions, feed coverage and timestamp behaviour were checked for the named provider.
- **UI-verified**: correct data and quality labels were observed in the target deployed terminal.
- **Released**: exact code commit is deployed and independently smoke-tested.

Do not collapse these evidence states into one progress percentage.
