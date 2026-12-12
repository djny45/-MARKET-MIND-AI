# Historical research adapter integration notes

This workstream adds optional macro/energy reference data to MARKET-MIND-AI.
It does not add live quote feeds, order execution, broker connections, or
wallet signing.

## Validated upstream contracts

### EIA API v2

- Route metadata: `GET https://api.eia.gov/v2/petroleum/pri/spt`
- Data route: `GET https://api.eia.gov/v2/petroleum/pri/spt/data/`
- Selected daily WTI series facet: `series=RWTC`
- Frequency: daily (period format YYYY-MM-DD)
- Observation units: `$/BBL`
- Registered API key is optional for limited public access; public key
  discovery is subject to a shared quota. Register at
  https://www.eia.gov/opendata/register.php for a dedicated key.

### FRED API v1

- Search endpoint: `/fred/series/search`
- Observation endpoint: `/fred/series/observations`
- WTI series: `DCOILWTICO`
- FRED web-service requests require an API key. Request one at
  https://fredaccount.stlouisfed.org/apikeys.
- Preserve observation date and real-time/vintage date separately.
- Value `.` denotes a missing observation and must not be parsed as zero.

## Bounded validation sample

On 2026-12-03, both providers returned WTI for 2026-12-01 as USD 86.72/barrel.
This is a daily reference observation, not an intraday quote or a guaranteed
continuously updating price. EIA's December 1 record was the latest item in
the bounded sample; provider publication/revision times must be respected.

## Implementation requirements before merge

- Implement EIA and FRED as a separate historical-series adapter interface,
  not as additions to the five-market snapshot quote registry.
- Store provider, series ID, native period/frequency, units, observation date,
  publication/vintage metadata, retrieved timestamp and source URL.
- Reject missing, non-numeric, malformed, or stale observations without
  converting them to zero.
- Bound date range and page size; support pagination only where needed.
- Keep provider credentials in backend runtime secrets. Never serialize them
  in API responses or browser configuration.
- Add mock-backed tests for pagination, missing values, duplicate periods,
  out-of-order periods, unit mismatch, request timeout and provider errors.
- Do not promote EIA/FRED observations to LIVE or DELAYED quote statuses.
