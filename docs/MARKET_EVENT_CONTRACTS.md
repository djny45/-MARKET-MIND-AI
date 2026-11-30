# Market event contracts and fixture replay

## Scope

The typed contracts in `backend/app/market_event_schemas.py` are provider-neutral
validation models for research imports. They do not authenticate a provider,
activate a feed, imply real-time availability, or authorize redistribution.

Supported event types:

- `trade`: price, quantity and side (`buy`, `sell`, or `unknown`).
- `quote`: bid/ask prices and sizes.
- `order_book_snapshot`: bounded bid and ask level arrays.
- `order_book_delta`: bid/ask update or delete; delete quantity must be zero.
- `liquidation`: long/short/unknown side, price, quantity and currency.
- `funding`: rate, interval and settlement currency.
- `open_interest`: value and unit.
- `fx_rate`: positive rate, distinct base/quote currencies and rate type.

Every event carries event ID, canonical instrument ID, provider, venue,
timezone-aware event and receive timestamps, optional non-negative sequence
number, a non-live research status, and quality metadata. The SQLite event store
persists quality metadata separately from the provider payload and adds the
column to existing stores when first opened.

## Deterministic replay checks

`backend/app/market_event_replay.py` validates fixture streams in supplied
order. It rejects duplicate event identities and out-of-order timestamps or
sequence numbers, reports sequence gaps, identifies observations older than
the caller-supplied freshness window, and records unknown trade-side IDs.
It does not reorder, interpolate, backfill or infer missing values.

CVD eligibility is false if any trade in the replay has unknown side. A feed
with incomplete classification must not be represented as fully classified.

## Data and licensing boundary

All current replay tests use offline fixtures. Provider identity, status and
quality fields are importer-supplied metadata, not independent attestation.
The existing licensing gate and provider-health registry remain authoritative
for future live/delayed activation. No provider adapter is enabled by this
change. Official API documentation, access terms, rate limits, data-use and
redistribution rights must be reviewed before any provider integration.
All functionality remains read-only and research-only; there is no broker
order placement, transaction signing or autonomous execution.
