# Commodity market-data readiness — gold, silver and crude oil

**Status: NOT CONNECTED.** This is a source-of-truth readiness note for the seven-market research scope. Instrument metadata is not a quote feed, and no provider is approved by this document.

## Verified repository state

The canonical reference catalogue contains these commodity identities:

| Research area | Reference symbols | Instrument distinction |
| --- | --- | --- |
| Gold | `XAUUSD`, `MCXGOLD`, `XAU-USDT-SWAP`, `XAUT-USDT`, `PAXG-USDT` | Spot/reference metal, MCX future, perpetual derivative and tokenized gold are different products |
| Silver | `XAGUSD`, `MCXSILVER` | Spot/reference metal and MCX future are different products |
| Crude oil | `WTI`, `BRENT`, `MCXCRUDE` | NYMEX WTI, ICE Brent and MCX crude futures are different contracts |

These rows are metadata-only. The instrument registry explicitly returns `quotes_included: false` and `metadata_status: reference_only`.

The current public quote-adapter set covers US equities, Indian equities, ECB EUR reference rates and CoinGecko crypto snapshots. It does **not** include a dedicated gold, silver or crude-oil provider adapter. The four-market bar-ingestion implementation likewise routes US equities, India equities, ECB forex reference rates and selected CoinGecko crypto candles; no commodity ingestion path is evidenced there.

## Required work before commodity observations can be enabled

1. Select a provider and exact product for each instrument class: spot/reference, exchange future, or tokenized asset. Never substitute one class for another.
2. Review current provider and venue terms for personal research, API access, caching, historical storage, display, non-display use and redistribution.
3. Record the provider's native symbol, venue, currency, unit, contract month/expiry where relevant, timezone, session calendar, timestamp semantics, correction policy and rate limits.
4. Implement a read-only adapter with bounded transport, rate limiting, explicit source attribution, event and retrieval timestamps, stale-data detection, and `UNAVAILABLE` on failures.
5. Add mocked contract tests, deterministic fixture tests, outage/rate-limit tests, and a runtime health check.
6. Keep all observations `HISTORICAL` unless the exact source and product have been reviewed and the deployment operator has recorded the required attestation. Public endpoint access alone is not proof of licensing or a live entitlement.
7. Validate the source at runtime and archive a redacted provider-status response before claiming coverage.

## Current acceptance status

| Requirement | Status |
| --- | --- |
| Gold/silver/crude reference identities | Present |
| Product/contract distinctions | Present in reference metadata |
| Dedicated commodity quote adapter | Not found |
| Dedicated commodity OHLCV ingestion | Not found |
| Verified commodity provider entitlement | Not evidenced |
| Live/delayed commodity feed | Not configured / not verified |
| Commodity runtime health evidence | Not available |

## Product boundary

This scope is read-only market-data research and educational analytics. It does not authorize broker connectivity, order routing, wallet signing, simulated order execution, or real-money trading. Do not represent a reference symbol, cached observation, synthetic fixture or historical fixing as a live executable price.

## Source files inspected

- `backend/app/instruments.py` — reference identities and `quotes_included: false`.
- `backend/app/markets.py` — seven-market taxonomy; explicitly taxonomy-only.
- `backend/app/provider_adapters.py` — four public quote adapters and their limitations.
- `backend/app/four_market_bars.py` — current OHLCV ingestion paths.
- `docs/FOUR-MARKET-PLATFORM.md` — provider and licensing boundaries.

This document records implementation gaps; it does not claim that an adapter or provider has been added.
