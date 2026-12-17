# Deploying the Motion AI 3D terminal

This app is a **standalone Next.js research terminal** (research-only, no
broker execution). It renders **verified provider observations only** and
shows explicit unavailable states whenever provenance cannot be established.
There is **no demo or synthetic mode**: no generated prices, agent metrics,
P&L or signals are ever substituted for real data.

## What happens at runtime

- **No `DATABASE_URL`** — the app boots and renders the terminal shell with
  explicit provider-unavailable states. `/api/health` reports the real
  database state; no synthetic data is served and no database connectivity
  is claimed.
- **Database present but unreachable** — requests settle within a bounded
  deadline (`DATABASE_TIMEOUT_MS`, default 4000 ms) and surface the same
  explicit unavailable states; `/api/health` carries a redacted diagnostic
  and no secret values.
- **With `DATABASE_URL`** — the required tables must already exist (see the
  migration steps below). The app performs **no self-seeding**: agent rows
  are only ever read, never generated. Quotes come exclusively from the
  approved read-only provider transports.

## Deploy to Vercel (recommended)

### 1. Create a PostgreSQL database

Use Neon, Supabase, Vercel Postgres, or any hosted PostgreSQL. Copy the
connection string — it is a secret and must never be committed.

### 2. Create the tables (one time, from your machine or CI)

```bash
cd landing-pages/motion-ai-3d-terminal
npm ci
# Option A: apply the schema directly (development / first deploy)
DATABASE_URL='postgresql://...' npx drizzle-kit push

# Option B: apply the committed, reproducible migration (recommended for prod)
DATABASE_URL='postgresql://...' npx drizzle-kit migrate
```

`drizzle.config.ts` reads `DATABASE_URL` from the environment (or `.env.local`
for local use) and **fails closed** if it is missing — it will never silently
target the old hardcoded localhost URL from the original ZIP. The committed
`drizzle/0000_initial_schema.sql` was generated from `src/db/schema.ts` and
verified with `drizzle-kit generate` ("No schema changes, nothing to migrate").

### 3. Configure the Vercel project

- **Root directory:** `landing-pages/motion-ai-3d-terminal`
  (set this in Project Settings → General so Vercel builds the correct app).
- **Framework:** Next.js (auto-detected; also pinned in `vercel.json`).
- **Build command:** `npm run build` · **Install command:** `npm ci`.
- **Environment variable:** `DATABASE_URL` = your connection string.
  Do **not** add `MARKET_MIND_API_URL` unless you have a reachable FastAPI
  backend; leaving it unset keeps the page fully self-contained.
- Never add secrets to the repository or to client-side `NEXT_PUBLIC_*`
  variables.

### 4. Deploy and verify

```bash
git push origin feature/motion-ai-3d-terminal
# or use the Vercel Git integration / CLI: vercel --prod
```

Then check:

- `GET /api/health` → real database state, no fabricated claims
- `GET /` → renders the terminal with verified data or explicit
  provider-unavailable labels
- `GET /api/market`, `/api/agents`, `/api/signals` → 200 with an honest
  `dataOrigin`; unavailable sources are labelled unavailable, never simulated

To verify against a running server:

```bash
npm run build && npm run start -- -p 3123 &
node scripts/verify-terminal.mjs
```

The harness checks the homepage, all API contracts, explicit data-origin
labels, absence of demo/synthetic claims, and honest health reporting. It
never reads or prints credentials.

## Other platforms

The same steps work on Netlify, Render, Railway or Fly.io. The only
requirements are Node.js 22+, `npm ci && npm run build`, and a `DATABASE_URL`
pointing at a reachable PostgreSQL instance. Set the build/start commands in
that platform's UI accordingly.

## Boundaries

- No broker execution, wallet keys, transaction signing, or real-money trading.
- No live market feed is claimed without a verified, provenance-labelled
  source. Keep the existing `dataOrigin` labelling if you add provider
  transports; never substitute synthetic values.
- The parent repository documents that **public deployment needs operator
  approval** (TLS, segmentation, independent review). Treat this guide as
  preparation only; decide and authorize the actual deployment yourself.