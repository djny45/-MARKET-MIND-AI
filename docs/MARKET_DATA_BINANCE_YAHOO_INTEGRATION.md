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


## Free-only rollout profile — verified against the current branch

This section records the free-only configuration requested for the five research groups. It does not grant data rights or turn historical/reference sources into live feeds.

| Market | Existing adapter in this branch | Credential | Honest output boundary |
| --- | --- | --- | --- |
| Crypto | `binance-public-crypto` (default) | None for public Spot endpoints | REST price snapshot; no exchange event timestamp, therefore not LIVE. USD aliases map to USDT and must display USDT. |
| Crypto aggregate | `coingecko-public` (optional separate adapter) | Current adapter sends no key | Aggregated snapshot; subject to public rate limits. A free Demo key is available from CoinGecko, but the current adapter does not yet read it. |
| Indian equities | `yahoo-india-nse-bse` | None | Unofficial daily historical closes only; incomplete coverage; no intraday/live claims. |
| US equities | `yahoo-us-equities` | None | Unofficial daily historical closes only; no intraday/live claims. |
| Forex | `ecb-reference-rates` | None | Daily EUR reference fixings and derived crosses; not executable OTC bid/ask prices. |
| Commodities | `eia-daily-crude-spot` (canonical); legacy SiftingIO adapter retained but not selected | `EIA_API_KEY` required | Daily WTI Cushing (`RWTC`) and Europe Brent (`RBRTE`) spot benchmarks, HISTORICAL, USD/barrel. No gold, silver, MCX or expiry-specific futures. |

### Credentials to configure

**Required for the current free-only baseline:** `EIA_API_KEY` is required only if daily WTI/Brent benchmark history is wanted. Register for a free EIA key and store it only in the backend environment. The adapter sends it in the required query parameter but uses a redacted limiter cache key and does not include the URL in error messages. Without the key, WTI/Brent return `UNAVAILABLE` with no price. Binance public Spot, Yahoo historical adapters and ECB reference rates do not require credentials.

**Do not configure `SIFTING_API_KEY` for this baseline.** The legacy SiftingIO adapter remains in code but is not the canonical commodities source.

**Optional future credential:** CoinGecko offers a free Demo API key. The current `CoinGeckoCryptoAdapter` does not send this key; adding support requires a separate code change and tests. Do not paste the key into chat.

**EIA energy research source (implemented, key-gated):** EIA provides free API keys and daily WTI and Brent spot series. The canonical commodity adapter now uses `eia-daily-crude-spot`. It returns daily historical/reference observations only, not MCX futures, intraday prices, or executable quotes.

### Runtime policy

1. Keep `MARKET_MIND_ATTESTED_DATA_SOURCES` empty until a provider's exact data product, terms, delay, caching and display rights have been reviewed.
2. Do not add provider keys to `NEXT_PUBLIC_*`, frontend bundles, source files, logs or chat. Backend secrets only.
3. Keep the existing provider labels and timestamps. Do not convert retrieval time into a market-event timestamp or label daily closes as live.
4. Preserve `UNAVAILABLE` for missing coverage. In particular, MCX gold/silver/crude futures and live Indian/US equity quotes remain unavailable unless an entitled feed is added.
5. Do not infer footprint bid/ask volume from OHLCV candles or aggregated snapshots; trade-side classification is a separate data requirement.
6. The terminal's current `/api/market` route is a separate frontend snapshot path. A healthy backend provider registry does not prove that this route is wired to it. Verify the actual production route before claiming the terminal is populated.

### Free-source references

- Binance public market-data-only endpoints: https://developers.binance.me/en/docs/products/spot/faqs/market_data_only
- CoinGecko Demo authentication and key handling: https://docs.coingecko.com/demo/reference/authentication
- EIA API documentation and free key registration: https://www.eia.gov/opendata/documentation.php
- EIA daily petroleum spot-price series: https://www.eia.gov/opendata/browser/petroleum/pri/spt?series=RWTC

### Acceptance checklist

- [ ] Provider status endpoint reports exact adapter names and credential presence without exposing values.
- [ ] Each market group returns source, event timestamp, retrieval timestamp, currency/unit and status.
- [ ] Historical/reference observations never display as LIVE or DELAYED.
- [ ] Missing instruments return `UNAVAILABLE`, not a generated or stale price.
- [ ] Rate-limit, timeout, malformed payload and provider outage tests pass.
- [ ] The production terminal route is verified to consume this normalized read-only data contract.
- [ ] No broker, account, order, wallet or signing endpoints are added.

### Monte Carlo trade-scenario intelligence (research-only)

`backend/app/quant_research/scenario_engine.py` evaluates a framed TP/SL setup
across 1,000, 5,000 or 10,000 reproducible simulated price paths from verified
historical returns or an explicitly labelled `SYNTHETIC` educational series.
Models: GBM, historical bootstrap, block bootstrap, regime-conditioned,
Student-t fat tails and GARCH(1,1) volatility clustering. First-touch TP/SL
ordering is resolved along the simulated path; intervals spanning both levels
are flagged ambiguous rather than guessed.

Risk output includes TP/SL/neither probabilities with 95% confidence
intervals, expected/median return, return distribution, maximum drawdown
percentiles, expected shortfall, volatility and execution-cost sensitivity,
chronological out-of-sample first-touch comparison, and correlation-grouped
Bayesian updates over verified order-flow/liquidity/SMC evidence. Missing
order-flow data remains `UNAVAILABLE`; no value is fabricated.

The shared service (`/api/research/scenarios/simulate` and
`/api/research/scenarios/agent/{worker_id}`) exposes simulation ID, instrument,
scenario count, TP/SL probabilities, expected return, risk metrics,
confidence intervals, provenance and assumptions to all 550 registered worker
templates without claiming independent autonomous agent execution. POST routes
require analyst authorization under user-auth mode; under deployment bearer
mode the shared bearer is downgraded to viewer by the existing policy. Reports
are exposed inside the existing `/quant-research` workspace and exported as
JSON/CSV/PDF with model version and provenance. No live orders, broker APIs,
guaranteed returns or fabricated probabilities exist in this subsystem.

### Statistical validation diagnostics

`backend/app/quant_research/statistical_validation.py` provides pure-numpy
ADF and KPSS stationarity tests, Ljung-Box autocorrelation (including squared
residuals), Engle ARCH-LM heteroskedasticity, percentile bootstrap confidence
intervals, Benjamini-Hochberg FDR across simultaneous tests, combined
`residual_diagnostics`, and chronological survivorship/look-ahead checks.
Walk-forward forecasting reuses `historical_forecasting.evaluate_walk_forward_forecast`;
critical values are approximate and outputs are research diagnostics, not
investment recommendations. These are exposed via `/api/quant/method/{method}`
and `/api/quant/run` and in the existing `/quant-research` Statistical
Validation tab.

### Walk-forward scenario universe validation

`backend/app/quant_research/scenario_validation.py` runs chronological
walk-forward folds across multiple verified instruments, comparing simulated
TP/SL probabilities against realized first-touch outcomes, applying
Benjamini-Hochberg FDR to binomial calibration tests, and computing
turnover/capacity diagnostics. Missing providers are returned as explicit
`UNAVAILABLE` rows and excluded from FDR; no probability or price is
fabricated. Exposed via `POST /api/research/scenarios/validate` (analyst
role under user-auth mode) and the existing Monte Carlo workspace tab.

### Provider-backed capacity and market-impact calibration

`backend/app/quant_research/capacity_calibration.py` computes observed
historical volume (ADV, rolling ADV, variability, bootstrap CI), turnover where
price/volume currency and units are declared, realized volatility, and genuine
L2 spread/depth only when verified snapshots exist. Square-root and
Almgren-Chriss impact are derived research estimates with documented
uncalibrated coefficients; volatility out-of-sample checks and FDR-adjusted
volume/ARCH tests are reported alongside explicit `UNAVAILABLE` reasons.
Commodities remain unavailable without verified historical OHLCV. Exposed via
`POST /api/research/capacity/calibrate` (analyst role under user-auth mode) and
the existing `/quant-research` Capacity & Impact tab. No database writes,
executable capacity limits, broker or order functionality are introduced.

Square-root coefficient estimation accepts only caller-supplied verified
execution/impact observations (participation, daily volatility, realized impact
in bps), with median coefficient, percentile-bootstrap CI, rolling coefficient
stability, chronological 70/30 holdout RMSE/MAE/MAPE and residual Ljung-Box
diagnostics. Without execution prints, the coefficient remains the unit
assumption with status `UNVALIDATED_UNCALIBRATED_COEFFICIENTS`. Volatility
scaling uses expanding-window walk-forward validation with lookahead guard and
bootstrap ratio CIs; volume autocorrelation uses Monte Carlo permutation
p-values alongside parametric Ljung-Box. Small-sample tests are excluded from
Benjamini-Hochberg FDR, with p-value methods and approximation labels reported.
Almgren-Chriss coefficients (eta/gamma/risk aversion) remain uncalibrated
assumptions with parameter-sensitivity scenarios. Provider symbol provenance is
preserved through normalization.

Universe-wide aggregation (`discover_capacity_universe`,
`calibrate_capacity_universe`) resolves each discovered instrument
independently from the instrument-master/provider catalog, deduplicates by
market and symbol, validates identifiers and bounded query parameters, and
reports exact exclusion reasons without allowing an unavailable instrument to
corrupt eligible results. Coverage statistics, eligible-only aggregates,
per-instrument provenance, autocorrelation-aware block-mean bootstrap CIs,
raw p-values and Benjamini-Hochberg q-values are returned. Only sample-adequate
tests with valid finite p-values enter the FDR family; p-value methods and
approximation labels are explicit. The shared FDR eligibility filter lives in
`statistical_validation.apply_fdr_family` and is used by both capacity and
Monte Carlo walk-forward validation. Scenario TP/SL calibration uses exact
two-sided binomial p-values (up to 2000 holdout observations, normal
approximation with continuity correction beyond that); a model is only
`VALIDATED`/`PARTIALLY_VALIDATED` when holdout and test evidence support it,
and becomes `UNVALIDATED` on FDR-significant miscalibration.

Instrument discovery and spec normalization are shared in
`quant_research/data.py` (`discover_instrument_universe`,
`normalize_instrument_spec`) and used by both capacity calibration and
walk-forward scenario validation, enforcing identical identifier, market-group,
interval and query-bound rules with duplicate exclusion. Scenario universe
validation validates all parameters before any data access (invalid models,
simulation counts, windows, alpha or bounds return HTTP 400/422 instead of
silent UNAVAILABLE rows), deduplicates specs, isolates provider failures and
reports coverage, exclusions and status counts alongside eligible-only summary
metrics. The `/quant-research` Walk-forward tab shows per-instrument raw
p-values, FDR q-values, p-value method and exclusion reasons. All research
POST routes enforce a shared 500k body cap; scenario numerics/series and
capacity order-book/signed-flow/impact series are length-bounded;
`student_t_df > 2` and `regime_window` are validated in the engine itself;
dataset specs are parsed with explicit client errors (HTTP 400) distinct from
provider unavailability (HTTP 503); `/api/quant/run` and `/api/quant/method/*`
are explicitly analyst-only in the sensitive-route policy.

Methodology references consulted (open source, no code copied):
`AshJha0/electronic-trading` (MIT) LEARN.md §3.9–3.10 on the square-root law
(`cost = Y·σ·√(Q/ADV)`, `Y` of order one, not fittable without parent-order
records) and Almgren-Chriss linear-impact conventions, and
`joshuapjacob/almgren-chriss-optimal-execution` (MIT) on the Almgren–Chriss
(2001) execution framework. A third candidate repository carried no license
and was not used. Square-root calibration therefore reports both robust
median and least-squares-through-origin coefficients with bootstrap CIs and
blocks `VALIDATED` status when the estimators diverge by more than a factor
of 1.5; each capacity report includes a per-model comparison (evidence class,
validation/coefficient status, sample sizes, error metrics or explicit
`UNAVAILABLE` reasons).

Report exports (`quant_research/exports.py`) preserve universe detail in
CSV/PDF: per-instrument rows are flattened with indexed keys, provider,
observation period, retrieval timestamp and capacity disclaimer are derived
from the first instrument when no dataset is supplied, and flattening is
depth/list/row bounded. Residual diagnostics route through the same shared
FDR family (`apply_fdr_family`) with labelled approximate p-values, per-test
q-values, KPSS explicitly excluded (no p-value reported), and an
autocorrelation-aware block-mean bootstrap when Ljung-Box detects dependence.
Square-root impact observations reject bool/string values rather than parsing
them into numeric participation/volatility. Microstructure models
(Almgren-Chriss, square-root, Avellaneda-Stoikov, Glosten-Milgrom, order-book
imbalance) reject bool/non-finite/out-of-bounds parameters and overflow with
explicit research errors instead of emitting infinities or non-finite costs;
Almgren-Chriss kappa is computed in log space and its trajectory in expm1
form for large kappa·T. Options analytics reject bool/non-finite parameters
(implied-volatility inputs validated before pricing, realized-volatility
periods validated separately, delta-hedging bounded maturity/step counts);
OU estimation rejects zero-variance spreads instead of emitting warnings and
unidentified estimates; caller-supplied GARCH parameters must be a complete
finite mapping (empty/invalid mappings fail closed rather than silently
falling back to estimation). Shared foundation numeric parsers
(`as_1d_array`/`as_matrix`) reject bool/string/complex leaves instead of
silently coercing them to floats (Decimal leaves remain accepted), and the
workflow audit response exposes only the audit filename, not the server path.
Diffusion estimation validates finite bounded `dt` (bool/inf previously
reached a ZeroDivisionError in OU half-life) and rejects zero-variance series
for OU/CIR AR(1) fits; turnover sizing rejects bool/non-finite parameters and
bounds capacity at 1e12; Johansen rejects zero-variance price columns and
non-boolean detrend instead of reporting degenerate rank statistics.
Stochastic simulators (Brownian/GBM/OU/CIR/Heston/Merton) validate finite,
non-bool, bounded parameters and horizons, guard GBM/Merton exponential
overflow explicitly, and fail closed if a simulation ever produces
non-finite paths instead of returning infinities. The delta-hedging module's
Black-Scholes Greeks likewise reject bool/non-finite/out-of-range inputs and
overflow to explicit errors (previously NaN Greeks), its simulations bound
paths/seed/costs, and the `/api/quant/delta-hedging` route bounds all query
parameters.

Opt-in trade-level Kyle's lambda uses genuine Binance public aggTrades
prints (`binance_aggtrades` in `public_data_backups.py`, keyless, rate-limited,
HISTORICAL-labelled): taker-signed quantities derive from the exchange
`isBuyerMaker` flag, price changes from consecutive prints. This is a
recent-trades horizon diagnostic bounded at 1000 prints/request — not a daily
Kyle lambda and not a substitute for parent-order execution records; weak
R² correctly yields `UNVALIDATED`. Requested per-instrument via
`include_trade_level_kyle` on the capacity endpoint; provider failures return
explicit `UNAVAILABLE` reasons without affecting other instruments. An
optional bucketed mode (`trade_bucket_seconds` + `trade_window_pages` ≤10)
paginates backwards from the latest prints, aggregates complete interior
buckets (signed volume, VWAP), and estimates Kyle's lambda at that bucket
horizon — live BTCUSDT smoke (10 pages, 5s buckets, 62 buckets) correctly
reports `UNVALIDATED` at R²≈0.03 rather than overstating evidence. Provider
adapters reject bool values at the shared `_finite` seam (all adapters) and
skip malformed Yahoo timestamp/close pairs instead of raising raw
`ValueError`/`OverflowError` from direct adapter calls; US/India fetchers
return explicit `UNAVAILABLE` quotes for any other parse failure, matching
the crypto/commodities adapters. Historical bar fetchers (`four_market_bars`,
Yahoo chart adapter) likewise drop bool/malformed rows per-bar instead of
aborting or coercing them, dedupe duplicate timestamps (ECB fixings,
CoinGecko candles), and validate limits as non-bool integers.

The SQLite market-data store re-validates every bar at the persistence boundary,
rejects mutated cross/naive/non-finite bars, deduplicates duplicate timestamps
with last-wins semantics and honest duplicate counts, and reuses bounded
integer limit validation across history, lineage, audit and overview readers.
Audit JSONL append overrides are bounded (max bytes 64–64MiB, retention 1–100),
records must be finite JSON objects, and log stats/append results expose names
rather than absolute filesystem paths. Stored-batch results include a SHA-256
provenance digest over symbol, interval, source/provider symbol, status,
retrieval timestamp and observation bounds. The Next.js research proxies
(quant, scenarios and capacity) enforce a 5 MB upstream JSON response cap as
well as the 500 kB request cap and server-side token injection; oversized
upstream payloads return a structured 502 with no credential disclosure.

### Activated research-agent runtime

The 550 registered templates in `workers.list_workers()` remain metadata; the
new `agent_live_runtime.py` activates individual profiles through the existing
`analytical_agent_tasks` SQLite supervisor queue via a new `agent_live_research`
task type (atomic claims, execution-token fencing, retry/cancel/recovery,
idempotency ledger, dead-letter table). Health checks (`health_check_agent`)
require brain validation, allowlisted skill execution and an actual bounded
read-only research probe before `READY` is recorded; shared-core LLM provider
status is reported honestly (`not_configured` when no credentials exist), with
deterministic quant analysis authoritative. Department-scoped tool and skill
allowlists reject unauthorized requests; all results carry OBSERVED / DERIVED /
MODEL_ESTIMATE / ASSUMPTION / UNAVAILABLE classifications and provenance.
Authenticated endpoints under `/api/agent-live/*` and the existing
`/quant-research` Agent Runtime tab display only real backend telemetry
(registered/ready/queued/running/completed/failed, heartbeats, executed skills,
task records, dead letters), never derived or fabricated agent activity.
Bounded cohort activation (`POST /api/agent-live/activate/cohort`, limit ≤20,
concurrency ≤4) executes one real health probe + research task per department
lead through the shared provider limiter; non-market departments use their
permitted `provider_status`/`collaboration_brief` tools rather than being
forced to request market history. A reproducible real-provider snapshot with
health-check results, persisted task IDs, supervisor dispatch, heartbeat and
skill execution records is stored in
`artifacts/agent-live-activation-evidence.json` (latest cohort: 19/20 division
leads READY, 1 commodities FAILED due to absent OHLCV, 40 skill executions,
20 persisted probe tasks, 530 templates still REGISTERED). Live research
enforces one running task per agent inside the claim transaction, records
skill frontmatter license/tools/dependency policy (rejecting prohibited tool
declarations), marks stale heartbeats offline and requeues interrupted tasks
via `/api/agent-live/recover`, and exposes lifecycle/error/retry/dead-letter
diagnostics at `/api/agent-live/tasks/{task_id}/diagnostics`.

### Reverse-engineered commodity futures OHLCV (opt-in)

A new `reverse-api-engineer` capture was attempted for Yahoo Gold futures
history, but its browser-agent SDK dependency (`npx opencode-ai serve`) failed
in this shell. Applying the already-reverse-engineered chart v8 endpoint
contract (`3536db551f87`) directly verified genuine daily OHLCV with positive
volume for `GC=F`, `CL=F` and `BZ=F`. `quant_research/data.py` now maps
explicit opt-in commodity symbols (`WTI`→`CL=F`, `BRENT`→`BZ=F`, `GOLD`→`GC=F`,
`SILVER`→`SI=F`, `NATGAS`→`NG=F`) through the existing Yahoo adapter with
`yahoo-commodity-futures` provenance, `provider_symbol`, `USD` / `USD per futures
contract unit` and explicit warnings that these are continuous futures, not EIA
daily spot or MCX contract-month futures. Published CME/ICE contract multipliers
(`WTI 1000 bbl`, `Brent 1000 bbl`, `Gold 100 oz`, `Silver 5000 oz`,
`Natural gas 10000 MMBtu`) are attached as documented metadata only — never used
to fabricate notional liquidity or executable depth. Unmapped commodities remain
`UNAVAILABLE`; EIA remains key-gated quote-only and is never converted into
OHLCV. Capacity reports include minimum sample checks, missing interval and
duplicate diagnostics, volume units/multiplier, and square-root/Almgren-Chriss
coefficients remain `UNVALIDATED_UNCALIBRATED_COEFFICIENTS`.

`agent_market_session.py` applies the endpoint contract documented by the
repository's `reverse-api-engineer` capture of Yahoo Finance's public quote
page (run `3536db551f87`) without copying any generated client: chart v8 meta
supplies OBSERVED exchange/timezone/currency/regularMarketTime/previousClose,
while the crumb-protected v7 `marketState` probe is best-effort. The basic
(`fc.yahoo.com` cookie + `query1` crumb) and CSRF consent fallback strategies
follow the methodology of the Apache-2.0 open-source `ranaroussi/yfinance`
project, implemented in stdlib only with Yahoo-domain-only bounded redirects,
rate limiting and no credentials. Both strategies are blocked on this host in
2026 (consent page now JS/CMP-driven without `csrfToken`/`sessionId` form
fields), so `marketState` remains explicitly `UNAVAILABLE` rather than guessed.
