# Open-source integration register

This register records upstream projects evaluated for MARKET-MIND-AI. A repository being listed here does not mean its code has been copied or its package has been installed. Each integration must pass API compatibility, licence, security, data-provenance and test review before adoption.

## Current terminal baseline

| Component | Upstream | Licence | Current use | Decision |
|---|---|---|---|---|
| Financial chart rendering | [TradingView Lightweight Charts](https://github.com/tradingview/lightweight-charts) | Apache-2.0 | Already present as `lightweight-charts` in the terminal package manifest | Keep as the existing candle-chart foundation; do not add a second chart renderer without a tested migration plan. |

## Evaluated additions

| Project | Upstream | Licence checked | Relevant capability | Integration decision |
|---|---|---|---|---|
| OpenAlgo Charts | [marketcalls/openalgo-charts](https://github.com/marketcalls/openalgo-charts) | Apache-2.0 (upstream LICENSE and package manifest) | Canvas charts, indicators, drawings, footprint/order-flow analysis, market profile and replay; package exposes separate optional entry points | First candidate for an isolated order-flow/market-profile evaluation. Use only chart/analysis modules. Do not import its optional order/trading widget or order-placement tier. |
| Vela | [LuxAlgo/Vela](https://github.com/LuxAlgo/Vela) | Apache-2.0 (upstream LICENSE) | Extensible TypeScript financial charting engine | Alternative chart-engine candidate only. Do not stack it alongside Lightweight Charts and OpenAlgo Charts without benchmark evidence. |
| Python Order Flow Indicators | [srlcarlg/srl-python-indicators](https://github.com/srlcarlg/srl-python-indicators) | Apache-2.0 (upstream repository metadata) | Footprint, volume/TPO profile, VWAP and Wyckoff-related analytical utilities | Candidate for backend research validation after API, dependency and test review; do not replace the existing pure footprint engine without parity tests. |

## Integration guardrails

1. **One shared intelligence core.** Open-source agent frameworks must not create competing model runtimes or 550 independent LLM instances. Specialist profiles remain routing/configuration metadata over the shared core.
2. **Research-only boundary.** Do not connect chart libraries or agent tools to broker order placement, account credentials, order tickets or automated execution. Exclude optional trading widgets and order-placement modules.
3. **Verified data only.** Upstream charting libraries render data; they do not make data current or trustworthy. All bars, trades and quotes must continue to come from the existing normalized provider adapters and retain source, retrieval time, status and interval provenance.
4. **No fabricated footprint.** OHLCV candles alone do not establish bid/ask volume at each price. Footprint and delta calculations require actual trade prints with defensible aggressor classification; unknown volume remains unclassified.
5. **Licence hygiene.** Pin exact versions, preserve upstream LICENSE/NOTICE files where required, record modifications, and review transitive dependencies before adding a package.
6. **No blind bulk copying.** Prefer small, isolated dependencies or reviewed algorithm ports over importing entire repositories. Run typecheck, unit tests, build, dependency audit and browser tests after each adoption.
7. **No deployment claims.** A source register or passing CI does not mean the feature is live in production.

## Next technical sequence

- Evaluate OpenAlgo Charts in a disposable integration branch against the current Lightweight Charts implementation, focusing on footprint/market-profile analysis only.
- Compare its footprint calculations with `src/lib/footprint.ts` using deterministic fixtures, including unknown aggressor volume, price-level rounding, time-bucket boundaries, POC and delta.
- Preserve the host engine's per-price `unclassifiedVolume`; OpenAlgo's `computeFootprint`/`FootprintAggregator` contract accepts only classified `bid`/`ask` prints, so unknown aggressor volume must not be coerced into either side during adaptation.
- Keep the existing implementation unless the upstream package demonstrates measurable correctness or maintenance benefits.
- Only after parity and compatibility checks, add a pinned dependency and a small adapter; keep the existing chart and fallback path intact.

## Verification notes

- OpenAlgo Charts upstream package manifest inspected at version 2.7.5; package declares Apache-2.0 and exposes separate base, profile, indicators, widget and trade entry points.
- Its optional widget/trade surface is deliberately excluded from this project's scope.
- Vela's upstream repository and Apache-2.0 LICENSE were inspected; it remains an alternative, not an additional runtime dependency.
- Links above point to upstream source repositories. Re-check licences and current versions at the time of implementation.

## Footprint compatibility findings

- The current host engine now exposes unclassified volume on each price cell as well as each time bucket. Directional buy/sell totals, delta and CVD remain based only on classified volume; unclassified volume is reported separately.
- OpenAlgo's documented footprint input uses `side: 'bid'` for an aggressive seller and `side: 'ask'` for an aggressive buyer. This is the inverse naming convention of the host's `sell`/`buy` values and requires an explicit, tested adapter mapping.
- OpenAlgo documents that footprint/order flow requires trade-by-trade prints with defensible aggressor classification; OHLCV bars or last-traded-price alone are insufficient. The host's mid-price fallback is an approximation and must remain explicitly labelled as inferred, not provider-classified.
- No package dependency or chart-renderer migration has been made. The current PR changes only the host footprint data model and regression tests; integration remains gated on package-level parity tests and CI.
