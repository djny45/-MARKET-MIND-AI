# Deploying the Motion AI 3D terminal

This app is a **research-only Next.js terminal**. It preserves the original
Three.js scene and adds server-side proxies to the existing FastAPI research
backend. It does not generate market prices, agent activity or trading signals.

## Runtime behavior

- **No `DATABASE_URL`** — the app builds and renders the terminal shell with
  explicit unavailable states. `/api/health` reports
  `database: "unconfigured"`; database-backed `/api/market` and `/api/agents`
  routes return HTTP 503 rather than synthetic data.
- **Database present but unreachable or schema-incomplete** — the same
  fail-closed behavior applies with bounded connection/query timeouts. No
  migration or seed is attempted at runtime.
- **With `DATABASE_URL`** — the app performs read-only schema/agent probes. The
  committed Drizzle migration must be applied only as a separately approved
  operator action. There is no self-seeding path.
- **`MARKET_MIND_API_URL` unset** — the liquidity, derivatives, daily
  intelligence, research workflow and market-structure panels report the
  backend as unconfigured/unavailable. The rest of the shell remains usable.
- **`MARKET_MIND_API_URL` set** — Next.js server routes call the existing
  FastAPI backend. Optional `MARKET_MIND_API_TOKEN` stays server-side.
- **`MARKET_MIND_HISTORY_API_URL` / `MARKET_MIND_HISTORY_API_TOKEN` unset** —
  the D1 research-bar strip reports unavailable. No FastAPI/SQLite fallback is
  silently substituted.

## Required environment boundaries

| Variable | Purpose | Exposure |
| --- | --- | --- |
| `DATABASE_URL` | Optional terminal PostgreSQL snapshot schema | Server only |
| `MARKET_MIND_API_URL` | FastAPI research backend base URL | Server only |
| `MARKET_MIND_API_TOKEN` | Optional FastAPI bearer token | Server only |
| `MARKET_MIND_HISTORY_API_URL` | Approved Cloudflare Worker base URL | Server only |
| `MARKET_MIND_HISTORY_API_TOKEN` | Dedicated Worker bearer token | Server only |
| `MARKET_MIND_INGEST_TOKEN` | Separate operator token for explicit D1 POST | Server only |
| `MARKET_MIND_VERCEL_BYPASS` | Optional protected-preview bypass | Server only |

Never put these values in `NEXT_PUBLIC_*` variables, browser bundles, logs or
agent prompts. Credential presence does not prove connectivity.

## Deploy to Vercel

### 1. Configure the project

- Root directory: `landing-pages/motion-ai-3d-terminal`
- Framework: Next.js
- Install: `npm ci`
- Build: `npm run build`
- Add only the environment variables required for the capabilities you intend
  to enable. A frontend-only deployment may leave all optional integrations
  unset and must show unavailable states.

### 2. Database actions are separate and explicit

Do not run `drizzle-kit push` against production as part of a normal deploy.
Review and apply the committed migration only with owner approval:

```bash
cd landing-pages/motion-ai-3d-terminal
npm ci
DATABASE_URL='postgresql://...' npx drizzle-kit migrate
```

No backend SQLite or D1 migration is performed by this command. Backend
SQLite migrations and the Cloudflare D1 migration have separate owners and
procedures.

### 3. Backend and Worker connectivity

1. Deploy/verify the FastAPI backend separately and set
   `MARKET_MIND_API_URL` (plus token if required).
2. Deploy the Worker only after supplying the real D1 database ID and secrets.
3. Verify authenticated Worker GET, authorized POST/read-back and D1 row count.
4. Set the approved Worker URL/token in the terminal environment.
5. Only then treat the corresponding research panels as connected.

### 4. Verify the actual preview

```bash
npm run build
npm run start -- --hostname 127.0.0.1 --port 3000
```

Check:

- `/api/health` reports database state honestly.
- `/api/liquidity`, `/api/research/derivatives`, `/api/research/daily`,
  `/api/research/intelligence` and `/api/research-bars` return either
  provider-attributed observations or explicit unavailable states.
- The homepage renders all research panels without page errors.
- No response contains a secret or a fabricated market value.
- Desktop and mobile layouts have no horizontal overflow.

The current local browser evidence is
`docs/external-evidence/phase5-unified-3d-evidence.json`.

## Boundaries

- No broker execution, wallet keys, transaction signing or real-money trading.
- No Tredye-owned endpoint is called.
- No Exocharts server integration is claimed without an authorized documented
  API.
- Public deployment requires explicit operator approval, TLS/ingress review,
  production provider evidence and the external checks in
  `docs/POST_VALIDATION_READINESS.md`.
- Local preview evidence is not production readiness.