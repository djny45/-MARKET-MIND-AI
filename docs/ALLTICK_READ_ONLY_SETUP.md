# AllTick credential and deployment boundary

Status: documentation only. This file does not connect AllTick, configure secrets, or authorize market-data display.

## Verified deployment state (2026-12-03)

- Cloudflare Worker: `market-mind-research-api`.
- Worker base URL: `https://market-mind-research-api.market-mind-research.workers.dev`.
- Worker has a D1 reference-instrument catalogue. Its five-market quote endpoint returns `UNAVAILABLE` with null prices because no provider quote adapter is connected.
- Cloudflare Worker secret listing was empty at the time of review.
- Vercel project: `motion-ai-3d-terminal`.
- `MARKET_MIND_API_URL` exists on selected Preview branches only; this is not a Production-wide setting.
- No AllTick adapter is deployed in the Worker.
- Existing Python AllTick PRs are draft and fail closed pending entitlement and written display/redistribution permission.

## Credential names and placement

| Platform | Variable | Purpose |
|---|---|---|
| Cloudflare Worker secret | `ALLTICK_API_TOKEN` | Provider credential for a future server-side AllTick adapter only |
| Cloudflare Worker secret | `API_TOKEN` | Bearer authentication for protected Worker API routes |
| Vercel project environment | `MARKET_MIND_API_URL` | Cloudflare Worker base URL |
| Vercel project environment | `MARKET_MIND_API_TOKEN` | Same value as the Worker `API_TOKEN`, sent as a Bearer token |

Never put `ALLTICK_API_TOKEN` in Vercel, browser code, a `NEXT_PUBLIC_*` variable, GitHub, logs, or a committed `.env` file. Do not paste credentials into issues or pull requests.

## Deployment sequence

1. Confirm the provider account's plan, symbol coverage, request limits, and data entitlement.
2. Obtain written permission for the intended display, caching, attribution, and redistribution use. Keep evidence outside source control if it contains confidential account material.
3. Only after a reviewed backend adapter exists, store `ALLTICK_API_TOKEN` as a Cloudflare Worker secret.
4. Set a separate strong `API_TOKEN` Worker secret. The current Worker authentication helper permits protected requests when this secret is absent, so production authentication must be verified before exposing protected routes.
5. Set Vercel `MARKET_MIND_API_URL` to the confirmed Worker URL and `MARKET_MIND_API_TOKEN` to the same backend token as `API_TOKEN`. Select only the intended deployment environments and redeploy.
6. Verify authentication, health, provenance, timestamps, stale-data rejection, and the explicit `UNAVAILABLE` state. Never infer that a stored credential means a feed is connected.

## Protocol and implementation blockers

- The existing Python parser in draft PR #153 labels `cmd_id=22004` as an incoming tick. The AllTick protocol reference must be checked against the actual message direction before accepting this parser; a subscription request must not be mistaken for a server tick update.
- No server-owned AllTick WebSocket lifecycle is deployed in the Cloudflare Worker.
- No AllTick quote adapter is registered in the deployed Worker.
- Do not display provider prices or `LIVE`/`DELAYED` status until the provider adapter, plan entitlement, and display rights have been independently verified.
- The product remains research-only: no broker execution, order routing, wallet signing, or real-money actions.

## Safe current behaviour

The current Worker should continue returning reference metadata and explicit `UNAVAILABLE` quote rows. A missing provider connection must never be replaced with simulated or invented prices.
