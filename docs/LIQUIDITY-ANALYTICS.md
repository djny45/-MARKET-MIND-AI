# Liquidity and Market-Microstructure Research

This project uses liquidity-related data for historical, descriptive research only. These modules do not produce trading instructions, order requests, or broker actions.

## Research library status (corrected 2026-11-24)

An earlier version of this document claimed that `third_party/srl-python-indicators/`
had been vendored with seven indicator modules. **That directory does not exist in
this repository** and no such modules are imported. The claim is retracted rather
than treated as delivered work. The current `third_party/` tree contains only
inert reference copies of Camofox Browser, FinceptTerminal and Freqtrade.

The implemented liquidity analytics are native and deterministic:
`backend/app/liquidity_indicators.py` exposes the volume profile endpoint below,
and the core indicator endpoint covers the listed volume indicators.

## Liquidity analytics inventory

The API now exposes `POST /api/indicators/liquidity-profile` for an OHLCV-based approximate volume profile. Request fields are `high`, `low`, `close`, `volume`, optional `bins` (2–500, default 48), and `value_area_pct` (1–100, default 70). The response includes the volume-at-price histogram, POC, value-area high/low, local high/low volume nodes, and explicit approximation metadata. It does not claim to be a true trade-level profile. Regression tests cover normal, flat-price, and invalid-input cases.

The existing core volume-indicator endpoint already covers OBV, ADL, Chaikin Oscillator, CMF, MFI, Force Index, Ease of Movement, VPT, NVI, PVI, VWAP, relative volume, volume oscillator, volume ROC and volume SMA.

The implemented volume-profile endpoint provides an OHLCV approximation only; tick-level order-flow modules are **not** implemented. The broader liquidity data model should distinguish the following input classes:

| Input data | Historical measurements supported |
|---|---|
| OHLCV bars | Volume profile approximation, POC/VAH/VAL, VWAP, relative volume |
| Trade prints with aggressor side | Buy/sell volume, delta, cumulative delta, trade imbalance, footprint summaries |
| Best bid/ask quotes | Quoted spread, midpoint, microprice, top-of-book imbalance |
| Multi-level order-book snapshots | Depth by level, depth imbalance, liquidity concentration, order-flow imbalance |
| Open-interest history | OI change and OI/volume descriptive series |
| Funding-rate history | Funding level and historical change |
| Liquidation event history | Historical liquidation counts and notional by time/side, if supplied by a licensed source |

Important limitations:
- OHLCV bars do not contain actual bid/ask depth, aggressor-side trades, open interest, funding, or liquidation events. Those fields must never be fabricated or inferred as if observed.
- Buy/sell delta and footprint values require tick/trade data with reliable side classification. OHLCV-only estimates must be explicitly labelled as proxies.
- POC/VAH/VAL and volume-at-price values calculated from bars are approximations unless trade-level price/volume data is available.
- The upstream modules import optional plotting and numerical libraries. Dependencies are not installed globally by this import; isolate them in a dedicated environment before enabling any adapter.
- Do not run upstream examples that fetch external market data or start their GUI. The core application remains historical-research-only.

## Candidate open-source references reviewed

- https://github.com/srlcarlg/srl-python-indicators — Apache-2.0; reviewed but **not** vendored (no source tree in this repository).
- https://github.com/bfolkens/py-market-profile — Market Profile implementation; license metadata needs additional verification before copying or redistributing.
- https://github.com/flowdrivenml/market-data-stream-processor — interesting cross-venue order-book/trade/OI/funding/liquidation research prototype; no clear license was verified, so it was not copied.
- https://github.com/AbhayAbm/Limit-order-book — educational order-book simulator; excluded because it includes order matching and order-entry GUI, which are outside this project's scope.

## Integration policy

Keep imported code isolated under `third_party/`. Any future adapter must:
1. accept explicit historical datasets only;
2. validate timestamp ordering, duplicate events, units, and missing fields;
3. return provenance and data-quality metadata;
4. distinguish observed values from approximations;
5. avoid execution, order routing, or actionable trade recommendations.


## Historical trade flow analytics

The historical trade-flow endpoint aggregates imported trade events into deterministic UTC time buckets:

- `GET /api/market-data/trade-flow?instrument_id=india:nse:RELIANCE&bucket_seconds=60&limit=5000`
- Optional filters: `provider`, `venue`, `start`, `end`.
- Each bucket reports trade count, total volume, buy volume, sell volume, unknown-side volume, known-side delta and side-classification coverage.
- Cumulative volume delta (CVD) is returned only when every trade in the queried sample has a known buy/sell side. If any event has unknown side, CVD is withheld for the entire sample; unknown volume is not treated as zero.
- The response reports matching vs sampled events and whether the configured limit truncated the sample.

Side labels are supplied by the historical importer and are not independently verified. A "buy" or "sell" classification must be interpreted according to the source's documented aggressor/initiator convention. These are descriptive historical analytics, not live order flow, signals or execution inputs.

## Real-time public liquidity integration (Phase 5)

The research terminal now has an explicit provider-observed liquidity path. It
uses public market data only and never substitutes a synthetic book, price,
volume, heatmap or signal.

### Sources

- `binance_spot_public_aggTrade`: reconnecting Binance Spot public aggregate
  trade WebSocket. Used for trade prints, volume, VWAP, price change and
  aggressor-side volume delta in the current feed buffer.
- `binance_spot_public_partialDepth`: reconnecting Binance Spot public partial
  depth WebSocket. Used for visible bid/ask levels, spread, depth imbalance,
  concentration, the liquidity heatmap and relative large-level observations.
- `okx-public`: public REST order-book snapshot fallback when the Binance depth
  stream is unavailable for a supported symbol. It is explicitly
  `HISTORICAL`, not a live stream.
- Yahoo Finance adapters: US/India historical observations only.
- `siftingio-commodities`: XAUUSD/XAGUSD/WTI/BRENT only when `SIFTING_API_KEY`
  is configured and the operator has attested the source. Otherwise the quote
  is `UNAVAILABLE`.

### API

- `GET /api/research/orderflow/live` — buffered Binance aggregate trades.
- `GET /api/research/orderflow/live/status` — trade-feed connection state.
- `GET /api/research/orderflow/depth` — latest Binance partial-depth snapshot.
- `GET /api/research/orderflow/depth/status` — depth-feed connection state.
- `GET /api/research/liquidity/snapshot` — combined depth, trade and quote
  observations plus deterministic research observations.
- `GET /api/terminal/four-market` — provider-labelled multi-market quotes.

Every response carries source/freshness metadata. `LIVE` is used only when the
corresponding public stream is connected and fresh. Missing, stale or invalid
inputs return `UNAVAILABLE` or `STALE`; no fallback price or liquidity value is
created.

### Calculations

The deterministic liquidity engine (`backend/app/liquidity_engine.py`) computes:

- best bid/ask, spread and spread in basis points;
- visible bid/ask depth and depth imbalance;
- top-1/top-5 concentration and Herfindahl-Hirschman concentration;
- a heatmap aggregated from actual order-book levels;
- relative large levels and large trades using the batch median and 95th
  percentile;
- trade volume, buy/sell volume, delta, pressure, VWAP and batch price change;
- evidence-backed research observations with empty `predictions` and
  `recommendations` arrays.

These are observations about a specific snapshot or feed buffer, not forecasts,
execution instructions, or claims of complete market liquidity.

### Terminal integration

The classic terminal (`frontend/public/market-terminal.html` and
`terminal.html`) no longer contains random prices, hardcoded market values,
mock order books, mock heatmaps, mock agent metrics or BUY/SELL signals. Both
pages are driven by `frontend/public/liquidity-terminal.js`, which renders only
backend observations and explicit unavailable states. The visual treatment
uses the project's 3D layered style without generating market values.

The 3D terminal keeps its existing scene and adds `LiquidityResearchPanel`
through `GET /api/liquidity`, a server-side proxy to the backend snapshot. The
asset selector covers supported crypto streams, Yahoo US/India symbols,
ECB-referenced forex and provider-gated commodities.

### Derivatives, funding and liquidation research (Phase 5.1)

`GET /api/research/derivatives/snapshot` reuses the existing
`exchange_intelligence.py` adapters and adds no new provider system:

- OKX funding rate, open interest and funding history for the requested swap;
- OKX filled liquidation events for the matching instrument family;
- Hyperliquid funding/open interest as a separate public-source observation;
- per-component source, status, event time, retrieval time and quality rows.

The OKX adapter now binds the requested instrument into the official public
endpoint and validates any returned `instId`. A BTC response can no longer be
returned under an ETH label. Query parameters are part of the provider cache
key, and responses with a mismatched symbol are rejected.

`build_derivatives_snapshot()` performs no network I/O. It labels provider
values as observed and explicitly names derived fields, including Hyperliquid
USD open interest and liquidation notional summaries. A failed component is
`UNAVAILABLE`; no zero price, zero funding rate or empty liquidation list is
presented as an observation.

### Provider capability and runtime quality

`provider_quality_report()` combines declared adapter capabilities with
separate in-process runtime observations. Capability metadata now includes
supported observations, access mode and official documentation references.
Runtime health starts as `not_observed` and only changes after a validated
adapter result. Credential presence is never counted as connectivity.

The report is exposed through `GET /api/terminal/providers` and the 3D
`ResearchOperationsPanel`. Tredye-owned endpoints are not used. Exocharts is
reported as an unverified external integration because no authorized public
server market-data API has been established.

### Unified 3D research panels

The existing 3D scene now hosts:

- `LiquidityResearchPanel` — depth, trades, heatmap and observations;
- `DerivativesResearchPanel` — funding, OI, liquidations and source quality;
- `DailyIntelligencePanel` — archived reports, quality scorecard and provider
  reliability;
- `ResearchOperationsPanel` — existing skill mappings, provider capabilities
  and external integration boundaries.

All browser requests go through server-side Next.js proxies. Backend and Worker
tokens remain server-side. No ECharts or additional chart library was added.
