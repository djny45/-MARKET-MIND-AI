# Tredye Research Integration — Feature-to-Existing-Module Mapping

Status: **pre-implementation audit**. The supplied
`tredye_reverse_engineering_report.pdf` was not present in the workspace; the
user supplied the report's capability description in text form. No Tredye
source code, assets, branding, analytics identifiers or undocumented endpoints
were copied. Findings are treated as research leads, not verified APIs.

## Audit scope

- `backend/app`: 268 files (134 Python modules)
- `frontend/src`: 16 files
- `.agents/skills/**`: existing skill pack (326 skills reported by `/api/skills` after PR #113 registration)
- `third_party/freqtrade`: vendored reference exchange classes, not wired in

## Mapping (Phase 14 acceptance table)

| Capability | Existing MARKET-MIND-AI module | Classification / action |
| --- | --- | --- |
| OKX provider | `.agents/skills/vibe-trading/skills/okx-market/` (docs/script only); `third_party/freqtrade/.../okx.py` (vendored, not imported) | **PARTIAL** — extend the existing `provider_adapters.py` registry with official public OKX V5 endpoints. Reuse `ProviderCapability`, `ProviderError`, `provider_policy.py` limiter, `market_data.py` contracts. |
| Coinbase provider | None | **MISSING** — add to the same adapter registry only for public reference/trade endpoints. A reference rate is never presented as an executable forex quote. |
| Bybit provider | `third_party/freqtrade/.../bybit.py` (vendored reference) | **PARTIAL** — implement a thin official-public-endpoint adapter in the existing registry; do not import vendored code. |
| Kraken provider | `third_party/freqtrade/.../kraken.py`, `krakenfutures.py` (vendored reference) | **PARTIAL** — same approach as Bybit. |
| Deribit provider / options | No adapter. `.agents/skills/vibe-trading/skills/options-advanced/` docs only; `indicators.py` realized vol only | **MISSING** — add official public options-ticker/index endpoints to the registry and a derived IV surface module if data supports it. Realized vol stays in `indicators.py`; no second analytics engine. |
| Hyperliquid provider | `third_party/freqtrade/.../hyperliquid.py` (vendored reference) | **PARTIAL** — thin official public-info adapter in the registry. |
| Fear & Greed | None | **MISSING** — alternative.me public endpoint under a new sentiment adapter in the registry, with source/timestamp provenance. |
| Gold analytics | `specialist_router.py:24` has a "gold" routing label only; no data adapter | **MISSING** — add a gold reference-price adapter to the same registry. Clearly distinguish spot/reference vs futures vs exchange-traded instruments. No synthetic gold prices. |
| Order-flow engine | `trade_flow.py` (`build_trade_flow_buckets`, buy/sell/CVD); `market_events.py` (`trade`, `quote`, `order_book_snapshot`, `open_interest`, `funding`); `market_event_quality.py`; API `/api/market-data/trade-flow`, `/api/market-data/events` | **PARTIAL** — extend `trade_flow.py` with notional, relative trade size, large-trade flags and market-flow summary. Reuse the existing event store; no new database or engine. |
| Order-book depth | `market_events.py` snapshot schema; `market_event_quality.py` crossed-book checks | **PARTIAL** — add a depth/imbalance computation that consumes existing snapshots; never interpret imbalance as directional proof. |
| Liquidation monitoring | No analytics; event schema has no liquidation type | **MISSING** — add a `liquidation` event type to `market_events.py` (extend, not replace) plus a summary in `trade_flow.py`, sourced from verified public feeds only. |
| Funding rate / OI | `market_events.py` already accepts `funding` and `open_interest` payloads; no derivation module | **PARTIAL** — add derivation/comparison helpers in the existing analytics module; preserve existing event contracts. |
| Options analytics | `indicators.py` realized vol; unregistered skill docs only | **PARTIAL/MISSING** — derive IV/Greeks in a new helper only if official Deribit data is actually fetched; reuse existing schemas for storage. |
| Indian broker connectors (FYERS/Upstox/Angel One/Dhan/Zerodha) | None. `docs/upstream-intelligence/...` mentions Dhan/Zerodha as upstream research notes only. Application auth modules are for platform users, not brokers. | **NOT PERMITTED / OUT OF SCOPE** — official broker APIs require credentials and approvals not present here. Implement a browser-side, credential-free *connection-status and sample-data labelling* surface only. No broker secrets to backend/agents/logs. No order execution. |
| Candlestick charts | `frontend/src/PriceChart.tsx` (lightweight-charts: candlestick, volume histogram, line, markers); `FourMarketChart.tsx`; `App.tsx` | **ALREADY IMPLEMENTED** — extend `PriceChart` with flow/liquidation/funding/OI overlays. Do **not** create another chart engine. |
| Market sentiment | `market_breadth.py`, `agent_collaboration.py`, `deep_analysis.py` (general summaries) | **PARTIAL** — feed Fear & Greed and flow indicators into the existing summary/report path, not a parallel engine. |
| Agent research skills | `workers.py` (550 profiles), `worker_registry.py`, `skill_catalog.py`, `research_skill_pack.py` (300 mm-skill-*), `worker_memory.py`, `analytical_agent_tasks.py`, `agent_network.py` | **ALREADY IMPLEMENTED** — reuse; extend task routing/skill references only. No new agents or duplicate skills. |
| Data provenance | `market_data.py`, `market_quotes.py`, `market_events.py`, `provider_health.py`, `provider_policy.py`, `data_licensing_gate.py`, `market_store.py` | **ALREADY IMPLEMENTED** — reuse every contract; new sources must pass the licensing gate and be labelled with source/event time/retrieval time/status. |
| Regulatory/disclosure docs | `README.md`, `SECURITY.md`, `docs/MARKET-COVERAGE.md`, `MARKET_DATA_LICENSING.md`, `DATA-LICENSING-GATE.md`, `FOUR-MARKET-PLATFORM.md` | **ALREADY IMPLEMENTED** — update these documents, do not create parallel ones. |

## Decisions

1. **One registry, one analytics engine, one chart.** All new data providers are
   added to `provider_adapters.py`/`four_market_bars.py`; all new flow analytics
   go into `trade_flow.py`/`market_events.py`; all overlays extend `PriceChart`.
2. **Licensing first.** `data_licensing_gate.py` blocks unlicensed live use.
   New public sources are registered as `pending_license_review` where
   appropriate and can never claim LIVE/DELAYED without attestation.
3. **Observed third-party endpoints** (`data.tredye.com/data/live.json`,
   `/api/cfno/okx`) are recorded as research leads only. No dependency on them.
4. **Brokers stay browser-side and credential-free** in this implementation;
   status labels and clearly-marked sample data only. No credential storage,
   no secrets in bundles/logs/agent memory, no execution.
5. **No duplicated docs.** Updates go into the existing platform/licensing docs.

## Files expected to change (all extensions)

- Extend: `backend/app/provider_adapters.py`, `backend/app/four_market_bars.py`,
  `backend/app/market_events.py`, `backend/app/trade_flow.py`,
  `backend/app/data_licensing_gate.py`, `frontend/src/PriceChart.tsx`,
  `frontend/src/FourMarketTerminal.tsx`, existing docs.
- Genuinely new (only where no existing module exists): a small
  `backend/app/market_intelligence.py` for cross-source research summaries and
  a `backend/app/exchange_intelligence_adapters.py` if venue endpoints cannot
  fit the existing adapter shape without distorting it. Each new file must be
  justified in the final report.

---

# Implementation Result (final)

The PDF was not available in the workspace. The operator supplied the report's
capability description in text form; that text was the only research reference.
No Tredye code, assets, branding, tracking/advertising scripts or undocumented
endpoints were copied or called.

## Reused (no duplicates created)

- **One provider architecture** — `provider_adapters.py` contracts,
  `market_quotes.py` `MarketQuote`, `market_data.py` `DataStatus`, and
  `provider_policy.py` limiter were reused by every new source.
- **One analytics engine** — `trade_flow.py` was extended (not replaced) with
  notional, relative size, large-trade detection, visual-dot payloads and
  liquidation summaries; `market_events.py` gained a `liquidation` event type.
- **One chart engine** — `PriceChart.tsx` was extended with trade-flow markers;
  no second chart library or component was added.
- **One agent ecosystem** — the existing 550-worker registry and 300-skill
  catalog were reused. Eight research topics map to existing allowlisted
  `mm-skill-*` entries; zero agents and zero skills were created.
- **One memory/provenance model** — findings use the existing `worker_memory`
  payload shape with source, event/retrieval timestamps, confidence and limits.
- **One licensing gate** — new public sources are `pending_license_review` and
  cannot claim LIVE/DELAYED; the two observed Tredye endpoints are on the
  unauthorized list.

## New files (only where nothing existing could be reused)

| File | Why existing modules were insufficient |
| --- | --- |
| `backend/app/exchange_intelligence.py` | No adapter existed for OKX, Coinbase, Bybit, Kraken, Deribit, Hyperliquid, Alternative.me or tokenized gold. It extends (does not replace) the provider registry and uses its contracts. |
| `backend/app/intelligence_research.py` | No routing existed from the new research topics to the existing skill catalog and evidence schema. |
| `frontend/src/IntelligencePanel.tsx` | No existing panel displayed the integrated venue/flow/sentiment/gold data with the required attribution and boundary disclosures. |
| Targeted tests | Existing suites did not cover the new sources, flow metrics or routing. |

## Verified exchange integrations (official public endpoints)

All returned HTTP 200 in bounded probes: OKX ticker/book/funding/OI, Coinbase
spot, Bybit ticker, Kraken ticker, Deribit index, Hyperliquid allMids,
Alternative.me Fear & Greed, CoinGecko PAX Gold. Six venue quotes rendered in a
real browser with `HISTORICAL` labels, sources and ages. OKX candles required
bar code `1D` (the report-style `1d` was rejected by the provider).

## Order flow

Trade notional, relative trade size, buy/sell flow, large-trade detection,
visual trade dots (green=buy, red=sell, amber=large/liquidation marker) and
liquidation summaries were added to the existing engine. Empty event stores
report `flow_direction: unavailable` and zero liquidations — no fabricated
activity. Depth is explicitly labelled as resting orders, not executed trades.

## Broker status

Not connected. `/api/brokers/status` reports all five brokers as
`not_connected`, `credential_storage: none`, `broker_execution: false`.
No broker credential path, token logging or order execution exists.

## Evidence

`docs/external-evidence/screenshots/exchange-intelligence-panel.png`,
`four-market-with-intelligence-full.png`,
`tredye-intelligence-evidence.json` (6 venue cards, 1 API call, 0 console errors).

## Test results

Backend full suite and frontend suites were re-run after all changes; see the
completion report for exact counts. No existing test was deleted; one licensing
manifest assertion was updated to reflect the honestly-expanded pending-review
list (a deliberate extension, not a regression).

### Test-isolation fix

A first batching implementation used an instance-level 60s cache in
`CoinGeckoCryptoAdapter`. That duplicated caching already provided by
`provider_policy` and leaked a real fetched price into offline tests that
patched the transport to fail. The redundant cache was removed; the constant
batched URL is cached only by the shared policy limiter. Offline tests are
green again, and one batched request still serves all crypto symbols.

### Exact test results (final run)

- Backend full suite: **1455 tests OK, 1 skipped**.
- Frontend Vitest: 24 files, 152 tests passed.
- Frontend `npm test`: 10 passed.
- `npm run typecheck:test`: clean.
- `npm run build`: production bundle created.

---

## Master execution pass — gaps completed (verified)

After the duplication audit, nine genuine gaps were completed by extending
existing modules only (checklist: `TREDYE-MASTER-EXECUTION-CHECKLIST.md`):

1. **Instrument registry extended** — `instruments.py` now carries the seven
   canonical USDT derivative/tokenized-gold contracts with explicit
   `contract_class` semantics; `instrument_master.py` gained a backward-compatible
   `contract_class` column and persists it. Spot, perpetual swaps, commodity
   swaps and tokenized gold are never interchangeable.
2. **Provider research extended** — `exchange_intelligence.py` now exposes OKX
   mark price, funding history, liquidations and daily candles; Deribit options
   metadata, DVOL and perpetual summary; Coinbase USD/INR reference rate. All
   verified live with real responses. OKX taker-volume and global long/short
   endpoints returned HTTP 404 and are explicitly recorded as unavailable.
3. **Order-book replay connected** — the existing `order_book_research.py` is
   now reachable via `GET /api/intelligence/order-book/replay`, preserving
   sequence-gap invalidation and returning only deterministic results.
4. **Flow analytics extended** — `trade_flow.py` gained taker-volume,
   long/short-ratio and time-aligned basis derivations over stored events only.
5. **Event quality extended** — `market_event_quality.py` gained missing-field
   and status-aware stale-event diagnostics; no event is repaired.
6. **Fixed OKX relay** — `exchange_relay.py` is an allowlist-only, fixed-path
   same-origin relay (no caller URLs, no credentials, no Tredye endpoints),
   modelled on the existing `browser_research.py` SSRF policy.
7. **LLM reliability extended** — `intelligence_core.py` now has bounded retry
   for transient errors and an active `check_provider_health()` exposed via
   `/api/intelligence-core/health`; offline deterministic mode is unaffected.
8. **Frontend research views** — `ResearchViews.tsx` adds seven view tabs inside
   the existing terminal, calling existing backend APIs; no second terminal,
   chart engine or analytics system.
9. **Dead code removed** — an unreachable duplicate bucket body in
   `trade_flow.py` was deleted without changing behavior.

Browser evidence: `docs/external-evidence/screenshots/research-views-options.png`,
`four-market-master-execution-full.png`, `research-views-evidence.json`
(7 tabs, real Deribit options payload, 0 console errors).


---

## Retrospective source audit — 2 December 2026

The full four-page `tredye_full_reverse_engineering_report.pdf` (analysis dated
26 November 2026) is now available in the project owner's Library and has been
reviewed. This supplements the original implementation note above: the
original implementation workspace did not contain the PDF, so the earlier
implementation was not based on a complete PDF review.

### Source-derived requirements and current boundary

| Report finding | MARKET-MIND-AI evidence / status | Audit result |
| --- | --- | --- |
| Public crypto feeds: OKX primary; Coinbase, Bybit, Kraken, Deribit and Hyperliquid | `exchange_intelligence.py` contains bounded public endpoint adapters and snapshot functions; provider status is HISTORICAL without attestation | **PARTIAL** — snapshot/reference research exists; this is not equivalent to Tredye's browser-side live feed |
| BTC/ETH spot, perpetual, futures and venue-specific instruments | Current adapter endpoints are predominantly fixed BTC examples; instrument registry has distinct contracts | **PARTIAL** — do not imply full multi-asset/venue coverage without per-instrument endpoint tests |
| Gold instruments: XAU-USDT-SWAP, XAUT-USDT and PAXG-USDT | CoinGecko PAXG reference is tokenized gold; commodity board's adapter is deliberately disabled and returns UNAVAILABLE | **GAP** — no verified XAU spot or gold perpetual feed; PAXG is not a substitute |
| OKX order books, liquidations, funding, OI, candles, taker volume, long/short ratios and mark price | Research functions and stored-event analytics exist; some endpoints were observed unavailable (HTTP 404) and order-book snapshots are not a full depth stream | **PARTIAL** — preserve explicit unavailable states; do not claim every Tredye metric is available |
| Deribit options chain, DVOL and perpetual summaries | Public research functions exist in `exchange_intelligence.py` | **PARTIAL** — requires endpoint-level freshness, symbol coverage and provenance checks before any LIVE claim |
| Hyperliquid funding and open interest | Adapter capability is declared; inspect actual functions and tests before claiming complete coverage | **NOT VERIFIED IN THIS AUDIT** |
| Coinbase USD/INR reference rate and trade stream | USD/INR reference endpoint exists; it is not an executable FX quote | **PARTIAL** — trade-stream coverage is not established by the reference-rate function |
| Alternative.me Fear & Greed | Daily public sentiment adapter exists | **IMPLEMENTED AS HISTORICAL RESEARCH**, not a trading signal |
| Seven research views: Overview, Money flow, Order flow, OI/Funding & Basis, Options, Liquidations, Backtest | Existing research views and APIs are documented in the implementation record | **PARTIAL** — view presence does not prove every source metric is populated or live |
| Live order-flow trade dots sized by notional, directional colouring and liquidation markers | Existing trade-flow calculations and chart markers are present | **PARTIAL** — stored-event analytics/visualization are not proof of a continuous live stream |
| NSE data only after a user connects their own broker; credentials and prices stay client-side; sample data otherwise | MARKET-MIND-AI intentionally has no broker OAuth, broker credentials, live NSE broker feed or execution path | **OUT OF SCOPE BY DESIGN** — keep broker connections disabled and do not copy/store credentials |
| Strictly read-only; no order placement, modification or cancellation | MARKET-MIND-AI remains research-only | **RETAINED SAFETY BOUNDARY** |

### Required next acceptance work

1. Add fixture-backed, per-instrument coverage tests for the existing public
   adapters (BTC, ETH and each supported gold representation); never treat a
   successful BTC probe as proof of all-symbol support.
2. Verify each advertised OKX/Deribit/Hyperliquid metric against its exact
   endpoint, response schema, event timestamp, retrieval timestamp and
   failure-state behavior. Keep HTTP 404 or unsupported endpoints explicitly
   unavailable.
3. Distinguish snapshot polling from WebSocket/streaming data in API contracts
   and UI labels. A cached REST snapshot must not be described as a live stream.
4. Keep gold spot, tokenized gold and gold derivatives as separate instrument
   classes. Do not label PAXG as XAU spot or as an MCX contract.
5. Keep Indian broker/NSE integration out of scope unless a separately
   approved, user-controlled, read-only architecture is designed and reviewed.
   No broker secrets, OAuth tokens or account data may be routed through agents.
6. Preserve provider licensing/attestation gates. Public endpoint accessibility
   alone is not permission to redistribute data or claim a LIVE feed.

This audit is based on the supplied reverse-engineering report and the
repository files reviewed on 2 December 2026. The report itself states that
full REA decompilation and AgentEnv capture were not performed; its observations
are therefore not a complete source-code specification.
