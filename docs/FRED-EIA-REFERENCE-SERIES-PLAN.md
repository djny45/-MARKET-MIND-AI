# FRED and EIA reference-series adapter plan

This branch extends MARKET-MIND-AI with research-only macroeconomic and energy
reference observations. It deliberately does not add intraday quotes, order
routing or broker execution.

## Why these sources

- FRED API v1 requires an API key. The planned adapter uses
  `series/search` to identify the series and `series/observations` to retrieve
  observations with both observation dates and real-time vintage dates.
- EIA API v2 exposes public routes and supports a public browser key for
  limited use; a registered API key is optional. Route metadata must be read
  before data requests so facet codes, frequency and units are not guessed.
- Both providers return dated economic/energy statistics, not streaming
  commodity quotes. Every record must preserve period, unit, provider,
  source URL, retrieval time and source update/vintage metadata.

## Initial WTI coverage

- EIA route: `petroleum/pri/spt`, facet `series=RWTC`, daily frequency.
- FRED series: `DCOILWTICO`, WTI Cushing daily price series.
- A limited validation read returned the same WTI value for 2026-12-01 from
  both providers (86.72 USD/barrel). That is a historical/reference observation
  and must not be shown in a live quote panel as a current quote.

## Required adapter behavior

1. Accept a fixed, allowlisted set of series/route definitions; do not turn the
   public API into an arbitrary URL proxy.
2. Enforce small date windows, bounded response size, bounded pagination,
   explicit connect/read timeouts and provider-specific rate limits.
3. Parse numeric strings with finite-number checks; EIA uses `.` for missing
   values, FRED uses `.` as a missing observation. Never coerce missing data
   to zero.
4. Preserve provider-native period, frequency, units, source URL and retrieval
   timestamp. FRED must preserve real-time vintage fields to make revisions
   auditable.
5. Keep daily data marked HISTORICAL. Do not populate intraday quote endpoints
   or silently mix these series with spot/futures instruments.
6. If a source is unavailable, return a typed unavailable state with no price.
7. Secrets must remain backend-only. Redact API keys from errors, logs and API
   responses. Never commit actual keys.

## Integration and tests

- Add normalized series-record contract separate from OHLCV quote bars.
- Add EIA and FRED clients with injectable HTTP transports to keep tests offline.
- Add tests for missing value markers, malformed units, non-finite values,
  duplicate periods, out-of-order periods, timeouts, 429/Retry-After,
  pagination, stale retrieval, source/vintage metadata and secret redaction.
- Expose read-only research-series API endpoints separate from
  `/api/terminal/five-market` live quote rows.
- Frontend labels must state date, frequency, unit and historical/reference
  status. No synthetic fallback.
- Add dashboard status for credential configured/absent and provider
  connectivity untested/healthy/unavailable; never return secret material.

## External validation used

- EIA: `https://api.eia.gov/v2/petroleum/pri/spt/data/`
- EIA API docs: `https://www.eia.gov/opendata/`
- FRED series: `https://fred.stlouisfed.org/series/DCOILWTICO`
- FRED key docs: `https://fred.stlouisfed.org/docs/api/api_key.html`

The sample retrieval in this phase used structured data provider access, not
the user's own deployed API keys. It proves source availability through that
retrieval path, not production credential validity or production deployment.
