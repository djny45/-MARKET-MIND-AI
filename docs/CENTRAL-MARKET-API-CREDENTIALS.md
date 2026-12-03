# Central market-data provider onboarding

Status: credential inventory and backend environment template added; provider
adapters, live connectivity and licensing approval are **not** implied by this
document or by the presence of environment-variable names.

## Design

All provider credentials belong to the backend process. The frontend and 3D
terminal must call the authenticated MARKET-MIND-AI API and must never receive
upstream provider secrets. A central provider registry should expose only
non-secret metadata: provider ID, supported markets/data types, credential
configured (boolean), health, rate-limit state, freshness, provenance and
licensing state. Never return credential values, request headers or secret
fragments.

Provider selection must be deterministic and capability-based, not a blind
retry across unrelated providers. A fallback is allowed only when the alternate
provider supports the same instrument, data type, interval and acceptable
freshness. Preserve the original source, event timestamp, retrieval timestamp,
currency, interval and data status. If no eligible provider succeeds, return
UNAVAILABLE with a reason; do not use synthetic fixtures as a fallback for
production prices.

## Credential inventory

| Provider | Backend variable | Intended use | Implementation status |
| --- | --- | --- | --- |
| SiftingIO | SIFTING_API_KEY | Commodity/reference market data | Existing authenticated adapter; verify coverage and entitlement |
| CoinGecko | Not required for the existing public adapter | Crypto snapshots and asset metadata | Existing public unauthenticated adapter; free-tier pacing/cache applies |
| FRED | FRED_API_KEY | US macroeconomic and rates series | Key required for FRED API v1; optional integration, not an existing core quote adapter |
| EIA | No key required for selected public EIA API route (registered key optional) | US petroleum/energy reference statistics | EIA API v2 route/data are accessible through public key discovery; data is daily/weekly/monthly/annual, not intraday quotes |
| Inception Labs | INCEPTION_API_KEY | Optional AI synthesis, not market prices | Existing optional integration; independently verify current model availability |

Public/keyless sources (for example Binance public endpoints, ECB reference
rates, SEC EDGAR and Yahoo/Stooq historical helpers) must remain separately
classified. Keyless does not mean unrestricted, licensed for redistribution,
real-time, or suitable for every market.

## Provider onboarding sequence

1. Create an account directly with the provider and obtain the key in its own
   dashboard. This repository cannot generate or retrieve third-party keys.
2. Review the exact product plan and terms: rate limits, market coverage,
   exchange entitlements, delay, caching, display, redistribution and retention.
3. Add the key to the backend secret store or a permission-restricted
   environment file. Do not commit a populated .env file.
4. Implement or verify a provider adapter against the normalized market-data
   contract. Add timeout, bounded response size, rate limiting, retry-after
   handling, schema validation and tests for missing/stale/duplicate data.
5. Test the credential with a bounded health/metadata request. Report only
   configured/valid/invalid status; never log the key or full authorization
   headers.
6. Obtain written licensing approval before adding the provider ID to
   MARKET_MIND_ATTESTED_DATA_SOURCES. Attestation is an operator declaration,
   not proof of legal rights.
7. Verify the public provider-status endpoint and the deployed terminal. A
   failed provider must show unavailable/stale status, never invented prices.

## Free-tier-first routing policy

- Prefer an eligible no-cost source only when its terms and freshness meet the
  request.
- Respect provider quotas and Retry-After; use bounded caching where terms allow.
- Route to a paid source only when explicitly configured and authorized.
- Do not silently switch to a different exchange, currency, instrument or
  timeframe.
- Expose provider, data status, event time and retrieval time alongside every
  displayed quote.
- Keep broker execution, wallet signing and order routing disabled.

## Environment variables

See backend/.env.example for empty placeholders. Configure secrets in the
backend runtime only. For Cloudflare Workers use Worker secrets; for a
container deployment use the platform's secret manager or a restricted
EnvironmentFile. Do not place upstream keys in VITE_*, NEXT_PUBLIC_* or any
browser-visible variable.

## Remaining implementation work

- Verify the actual SiftingIO product endpoints, supported instruments and account entitlement. The current published Commodities Free tier is $0, 10,000 REST calls/month and 60 requests/minute for internal non-commercial evaluation; Builder is $99/month for individual/internal use; Pro is $299/month and includes commercial use/customer-facing display subject to plan terms.
- Keep the existing CoinGecko public adapter; add paid credentials only if there is a demonstrated endpoint/plan requirement.
- Implement/test FRED macro-series adapter using `series/search` and `series/observations`.
- Implement/test EIA adapter using route metadata plus observations; keyless public discovery works for limited usage, registered EIA key is optional.
- Keep EIA/FRED values classified as dated historical/reference series; never surface them as intraday spot quotes.
- Add one provider registry/credential-status endpoint with secret redaction.
- Add capability-matched fallback tests and provider health/staleness tests.
- Complete licensing review and operator attestation for every source.
- Validate production deployment and terminal rendering with real provider
  responses; do not claim completion from configuration alone.
