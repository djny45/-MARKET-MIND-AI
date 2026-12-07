# Current implementation status

Last verified: 2026-12-07 against
`integration/terminal-fail-closed-2026-12-07` at
`702dc007c8620258501252126ddee60622d9ae00` (Phase 4/5 fixes applied on
top of the preserved December 7 merge `3994c9d7`).

This is the short, current-facing status. Historical reports in `docs/` and
the repository root are point-in-time evidence; where they disagree with this
file, treat this file plus the code and current CI as authoritative.

## Runtime boundary

- Research only. No broker execution, wallet signing, order routing or live
  autonomous agents.
- `/api/health` and `/api/ready` are unauthenticated probes; the rest of the
  API is protected only when the documented auth environment variables are
  enabled.
- The 550 worker profiles are validated **templates** coordinated by one
  shared intelligence core. They are not 550 running models or continuously
  autonomous processes. `worker_registry.evaluate_registry()` reports
  `profiles_are_templates=True`, `independent_models=False` and
  `llm_inference_enabled=False`.

## Components

| Component | Current state |
|---|---|
| FastAPI backend | 137 modules, 201 API route/method registrations, SQLite WAL persistence. |
| Agent task lifecycle | Durable SQLite queue plus `agent-supervisor` Compose service, bounded claims, retries and recovery. |
| Skill catalog | 326 allowlisted entries, including a complete 300-section research pack. Skills are advisory text attached to workflows, not executable plugins. |
| Learning/benchmarks | Skill integrity is exposed at `GET /api/skills/integrity` and shown in the skill library UI. Most promotion/shadow/benchmark-store modules remain tested but unmounted. |
| React terminal (`frontend/`) | Unit tests, UI tests, typecheck and production build pass. |
| 3D terminal | Fail-closed. Generated `agents.ts` and `demoSnapshot.ts` are removed. API routes for agents, signals and scan return explicit 503 unavailable payloads. |
| Market data | Yahoo US/India (native 15m/1h/1d), ECB daily FX, CoinGecko crypto, SiftingIO commodities when credentialled, and fixture-tested backups. No live provider is configured or independently verified. |
| 4h candles | Not supported for Yahoo US/India. 1h candles are never relabelled as 4h. |
| PostgreSQL | Used only by the Next.js terminal. The backend store is SQLite. |
| Cloudflare D1 | Implemented only on PR branches #178/#180, not on this branch. |
| Docker Compose | Backend, supervisor and frontend verified; optional n8n profile. |
| Vercel production | Stale build. It serves synthetic demo data and stale live/online labels. Deployment is quota-blocked and requires explicit approval. |

## Verified commands

On the integration branch after the Phase 4 fixes:

```text
PYTHONPATH=backend python -m unittest discover -s backend/tests
1634 tests, OK (skipped=1)
frontend:  10 unit, 166 UI, typecheck, production build
terminal:  typecheck, lint, 4 adapter tests, production build,
           verify-terminal 26/26, verify-unreachable-db 21/21
```

On PR #182 worktree `ae63baab` (independently re-verified):

```text
backend:   1573 tests, OK (skipped=1)
frontend:  10 unit, 164 UI, typecheck, build, Playwright 9/9
terminal:  typecheck, lint, build, verify-terminal 25/25, verify-unreachable-db 21/21
```

Dependency and container checks run in this session: `pip-audit`,
`npm audit` for both frontend projects, Trivy filesystem/config, Drizzle
`check`, and Docker Compose up/readiness/down.

## Provider connectivity checks (2026-12-07 UTC)

These were one-off read-only requests from Cloud Shell. They confirm network
reachability and response shape only; they do not establish licensing,
attestation, a production feed, or a continuously verified connection.

| Provider | Result |
|---|---|
| Binance public klines | HTTP 200. Two native 1h BTCUSDT candles, open times 02:00Z and 03:00Z, validated OHLCV fields. |
| CoinGecko simple price | HTTP 200. BTC/USD 47055 with `last_updated_at` 03:22:24Z (about 2 minutes before the check). |
| ECB euro reference rates | HTTP 200. CSV fixings for 2026-12-03 and 2026-12-04, USD per EUR. |
| Frankfurter backup | HTTP 301 to `api.frankfurter.dev/v1/...`; following the redirect returns HTTP 200 and 2026-12-04 USD/EUR. |
| Yahoo chart | HTTP 429 from the shared Cloud Shell egress address. No data accepted; adapter must surface this as a provider failure. |
| Stooq | HTTP 200 with a JavaScript anti-bot challenge, not CSV. The Stooq adapter is not mounted on the API and must not be treated as a working production source. |
| SiftingIO commodities | Not checked: requires a backend credential that is not configured. |

The application continues to return explicit unavailable states rather than
substituting synthetic prices when a provider is not attested, fails, or is
rate-limited.

## Related audit

See [PR-AUDIT-2026-12-07.md](PR-AUDIT-2026-12-07.md) for the complete
classification of all 52 open PRs, reproduced failure causes and a
dependency-aware merge order.

## Known blockers

1. No pushed integration branch or CI run for the December 7 merge yet.
2. PR #160 and PR #181 overlap PR #182; #160 and #181 are not ancestors of
   the integration branch.
3. Market Lab/SMC/Order Flow and the D1 bridge remain on unmerged PR chains.
4. Production deployment needs a reachable backend, a database migration and
   Vercel quota/credentials.
