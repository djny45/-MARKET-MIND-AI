# Market-data licensing and legal review (2026-11-23)

Status: **review of code and configuration only; no legal approval is claimed.**

## Verified implementation facts

- `backend/app/data_licensing_gate.py` blocks unauthorized providers; no
  licensed live/delayed provider is configured.
- `GET /api/providers/status` reports `no_live_provider_configured` and lists
  only the synthetic fixture adapter as available.
- `backend/app/market_data.py` distinguishes `live`, `delayed`, `historical`
  and `synthetic`; the sample endpoint returns a labelled synthetic batch.
- Yahoo/Stooq historical adapters are best-effort research helpers and attach
  warnings that the data is not real-time or execution-grade. Their redistribution
  and API terms are **not** verified by this repository.
- `POST /api/market-data/store` now rejects live/delayed claims unless the
  source is listed in `MARKET_MIND_ATTESTED_DATA_SOURCES`, which is empty by
  default.

## Unresolved legal requirements (operator action)

1. Identify the exact provider and data product intended for use.
2. Obtain and archive the provider's license/terms, including redistribution,
   caching, delay and attribution clauses.
3. Record written legal approval with date and approver before enabling any
   live or delayed source.
4. Configure `MARKET_MIND_ATTESTED_DATA_SOURCES` with only approved source IDs;
   place credentials in a 0600 environment file, never in code or logs.
5. Verify `GET /api/providers/status` afterwards and archive the response as
   evidence.

No credentials, license approvals or market prices have been invented. The
platform must not display live/delayed labels until steps 1–5 are completed.


## AllTick evaluation (verified 2026-12-03)

Status: **technical documentation reviewed; no AllTick account, token, plan entitlement, or display licence has been verified. No AllTick adapter is connected.**

### Official API evidence

- Official product catalogue: https://alltick.co/apis/en/product-codes/commodities
  - Product codes documented for the commodity API are case-sensitive: `GOLD`, `Silver`, `UKOIL` (Brent), and `USOIL` (WTI), among others.
  - The page links its supported product list and states that unsupported codes are not supported. Do not substitute `XAUUSD`, `XAGUSD`, `WTIUSD`, or `UKOUSD` without a provider-confirmed mapping.
- Official WebSocket examples: https://alltick.co/apis/en/websocket/websocket-request-example
  - Commodity/FX/crypto gateway: `wss://quote.alltick.co/quote-b-ws-api`.
  - Stock gateway: `wss://quote.alltick.co/quote-stock-b-ws-api`.
  - The example sends heartbeat `cmd_id=22000` every 10 seconds; tick subscriptions use `cmd_id=22004` (the official example also demonstrates order-book subscription `22002`).
  - Treat the example as protocol illustration, not production-ready code; it does not supply the complete reconnect, sequencing, entitlement, and lifecycle checks required by this repository.
- Official WebSocket gateway description: https://alltick.co/apis/en/integration-process/websocket-quotes-api-address-description
  - Token is supplied in the server-side WebSocket connection URL. It must never be sent to the browser or written into logs.
- Official FAQ: https://alltick.co/faqs
  - Public display of quotes on consumer-facing websites/apps may require a specific data-display licence.
  - Redistribution/resale is generally restricted and is governed by the applicable terms/license.
- Official terms: https://alltick.co/terms
  - AllTick states it and its licensors retain IP rights in the data/services and that dissemination/exploitation requires explicit written consent.

### Current integration decision

1. Keep `alltick-websocket` out of `MARKET_MIND_ATTESTED_DATA_SOURCES` until the account owner has written confirmation of data-display rights, and keep the public terminal unavailable for this source until that review is complete.
2. If implemented before approval, allow only mock-based protocol tests and a disabled-by-default connector. Do not connect to a live endpoint with an unverified token/plan or publish received quotes to end users.
3. Implement exact code mappings from the official catalogue. Treat the product's contract type, quote currency, unit, venue, and market session as provider-specific metadata; do not map AllTick commodity CFDs to MCX futures.
4. Preserve event time, ingestion time, sequence, exact raw product code and source provenance. Reject malformed, future, stale, duplicate, and out-of-order updates.
5. Use one backend-owned connection per gateway and plan entitlement, with bounded reconnect, heartbeat, subscription replacement and rate-limit handling. Browser clients must consume only the existing backend quote API.

### Operator evidence still required

- An AllTick API token configured server-side (never pasted into chat or committed).
- Account plan and current connection/symbol limits for that token.
- Exact product list entitlement for each required symbol.
- Written confirmation that the intended deployment (private research or public display) is covered by the licence, including caching, attribution, and redistribution conditions.
- A dated operator approval record and explicit attestation of `alltick-websocket` before any LIVE/DELAYED claim.

Until then, AllTick is **evaluated, not integrated or live**. The existing SiftingIO adapter and other providers remain unchanged. MCX-specific futures remain unavailable unless the exact MCX contract and data entitlement are independently confirmed.
