# Commodities research board

## Scope

Add a fifth first-class market group, `commodities`, to the MARKET-MIND-AI research terminal. Initial coverage:

| Instrument ID | Display name | Benchmark identity | Quote currency | Unit |
|---|---|---|---|---|
| `commodities:gold:spot` | Gold | Spot gold; provider-native benchmark must be recorded | USD | troy ounce |
| `commodities:silver:spot` | Silver | Spot silver; provider-native benchmark must be recorded | USD | troy ounce |
| `commodities:crude:WTI` | Crude oil (WTI) | Provider WTI reference series; not a dated NYMEX futures contract | USD | barrel |
| `commodities:crude:BRENT` | Crude oil (Brent) | Provider Brent reference series; not a dated ICE futures contract | USD | barrel |

WTI and Brent are distinct benchmarks and must never be silently combined. The current SiftingIO adapter maps WTI to `WTIUSD` and Brent to `UKOUSD` as provider reference series; neither is represented as a dated NYMEX/ICE futures contract. If a future source reports exchange-traded futures, preserve the contract month and expiry; do not label a futures quote as spot or as a generic reference series. Provider-native symbol, venue/market, contract identity, currency, unit and timezone must be retained.

## Terminal requirements

- Add a dedicated Commodities group beside India, US, Crypto and Forex.
- Show Gold, Silver, WTI and Brent as separate instruments.
- Show last observation, source, event timestamp, received timestamp, quote currency, unit, benchmark/contract identity and freshness.
- Provide historical charting only when valid historical observations exist.
- Display status per instrument: `LIVE`, `DELAYED`, `HISTORICAL` or `UNAVAILABLE`.
- Show an explicit empty/unavailable state when no valid observation exists. Never fill gaps with synthetic or stale prices.
- Refreshing the page or polling an endpoint does not make data a live stream. A true live label requires an approved source and verified feed semantics.

## Data and licensing gates

This board is read-only research and education. It must not place orders, connect to a broker, generate trade instructions, or imply that a displayed quote is executable.

Do not enable a provider until an adult account holder/parent or guardian has arranged any required provider agreement and confirmed that the permitted use covers the intended display, storage, analysis and any machine-learning processing. Record the provider, exact product/feed, permitted markets/instruments, delay, retention, display/non-display rights, attribution, rate limits and approval evidence in the provider registry. Keep credentials in deployment secrets; never commit or paste secrets into source control or chat.

Publicly reachable endpoints are not automatically licensed for every use. If permissions are unclear, leave the adapter disabled and report `no_live_provider_configured` or `UNAVAILABLE`; do not bypass licensing or age requirements.

## Acceptance criteria

1. Instrument master recognizes Gold, Silver, WTI and Brent with explicit units and benchmark/contract identity.
2. API and UI expose the commodities group and distinguish spot from futures contracts.
3. Every observation includes source, event time, received time and status.
4. Stale, missing, malformed or failed observations are visibly marked and never replaced with invented prices.
5. Tests cover unit/benchmark validation, missing data, provider failure, stale observations and status labelling.
6. No provider is marked live by default; live status requires a separately approved and attested provider.
7. The commodities board remains read-only and has no order-execution path.
