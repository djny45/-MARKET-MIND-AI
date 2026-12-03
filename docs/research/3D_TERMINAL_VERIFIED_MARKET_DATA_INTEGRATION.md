# 3D terminal verified market-data integration contract

## Purpose

Connect the 3D terminal's displayed market strip, watchlist and asset detail
cards to the existing normalized five-market quote service. This is an
implementation contract, not a claim that the terminal is connected today.

## Current verified repository state

- `src/lib/market.ts` defines static `basePrice` values for the terminal's
  instruments. The crypto descriptions explicitly identify BTC/ETH as
  synthetic.
- `src/lib/demoSnapshot.ts` generates deterministic demo instrument values.
- `src/lib/snapshot.ts` serves that demo snapshot when the database is not
  configured or is unreachable.
- `src/app/api/market/route.ts` returns that snapshot with `demo` and
  `dataOrigin` fields.
- `src/app/api/five-market/route.ts` is a server-side proxy to
  `MARKET_MIND_API_URL/api/terminal/five-market`.
- The backend's `four_market_terminal.py` and `market_quotes.py` already
  provide source-attributed quote rows with event timestamps, retrieval
  timestamps, status, staleness and explicit `UNAVAILABLE` states.
- Backend `MarketQuote` requires exact source attestation before any
  `LIVE` or `DELAYED` status can be returned. Attestation must not be
  manufactured by the frontend.

## Required architecture

1. The server-side `/api/five-market` proxy is the only browser-facing path to
   the normalized quote service. It must keep any optional bearer token
   server-side, use `cache: no-store`, bound request time, and return
   `UNAVAILABLE`/HTTP error on missing configuration or upstream failure.
2. The client terminal must fetch `/api/five-market` and render normalized
   quote rows directly. It must not join a missing quote with a static
   `basePrice`, a prior quote from a different symbol, or a synthetic sample.
3. Each instrument row must preserve provider/source, status label, event
   timestamp, retrieved timestamp, age, stale flag, quote type, and reason.
4. `LIVE` can only display when the backend returns status `LIVE` after
   operator attestation of the exact provider. A successful HTTP request is
   not proof of a live quote. `HISTORICAL`, `DELAYED`, `SYNTHETIC`,
   `UNAVAILABLE` and `STALE` must remain distinct.
5. Missing, stale or unavailable values must render as `—` (or a clearly
   labelled last-observation view where explicitly supported), never as a
   changing placeholder or synthetic number in the live-price component.
6. Agent profiles, educational explanations and deterministic research
   calculations may remain in a separate demo/research layer but must not
   generate or modify market prices or be presented as exchange observations.

## Symbol mapping

Use the persistent instrument master and explicit reviewed mappings between
3D terminal symbols and backend catalogue symbols. Do not infer symbol
identity from display labels or convert contracts across venues. MCX futures,
spot bullion, US indices and currency reference rates are distinct instruments.

## Acceptance tests

- With no `MARKET_MIND_API_URL`, the terminal reports quote service
  unavailable and displays no numeric live-price value.
- With an unreachable upstream, show `UNAVAILABLE`, reason and retry state.
- A quote returned as `HISTORICAL` or `DELAYED` remains so in every panel.
- A stale quote shows `STALE` and its age; it is never upgraded because the
  HTTP response succeeded recently.
- `LIVE` is displayed only for an exact backend source name present in the
  backend operator-attested set and after freshness validation.
- Partial market coverage displays only returned instruments; missing
  symbols remain unavailable and are not filled from the demo catalogue.
- Source, event time and retrieval time remain visible in the quote detail.
- Browser tests assert that static synthetic price anchors never appear in
  the provider-backed price strip.
- Existing agent, skill and chart UI remains operable without affecting quote
  status or values.

## Deployment gate

Do not deploy or claim live status until all of the following are evidenced:

- Backend provider network request succeeds from the deployed backend.
- The specific instrument's provider, exchange and quote type are correct.
- Event timestamp and retrieval timestamp are exposed and within the documented
  freshness window.
- Required operator/provider licensing review and exact source attestation
  are complete.
- End-to-end browser test shows the same source, status and price as the
  backend response.
- Failure injection confirms the UI falls back to unavailable, not demo prices.

## Non-goals

- No brokerage, account credentials, wallet signing, order routing or
  transaction execution.
- No claim that a public webpage, cached chart, demo fixture or successful
  deployment is a real-time market-data licence or a live market feed.
