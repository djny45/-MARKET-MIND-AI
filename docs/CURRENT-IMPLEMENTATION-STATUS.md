# Current implementation status

Last verified: 2026-12-08 against `feat/real-liquidity-terminal` after the
unified intelligence/liquidity integration.

This is the short, current-facing status. Historical reports in `docs/` are
point-in-time evidence; where they disagree with this file, treat this file,
the source code and current CI as authoritative.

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
| FastAPI backend | Research-only API. SQLite WAL is authoritative for market bars, tasks, memory and daily archives. Full suite: 1,768 tests, 1 skipped. |
| Agent task lifecycle | Durable SQLite queue plus `agent-supervisor` Compose service, bounded claims, retries and recovery. |
| Skill catalog | 326 allowlisted entries, including a complete 300-section research pack. Skills are advisory text attached to workflows, not executable plugins. |
| Learning/benchmarks | Structural quality evaluation and append-only research records remain research-only; no autonomous promotion is claimed. |
| React terminal (`frontend/`) | API-driven classic terminal and research views; unit, UI, typecheck, build and browser tests pass. |
| 3D terminal | Existing Three.js scene preserved. Adds provider-attributed liquidity, derivatives, daily intelligence and research-workflow panels via server-side proxies. |
| Market data | Binance public trade/depth WebSockets, OKX public REST historical snapshots, Yahoo historical equities, ECB daily FX, and credential/attestation-gated commodities. LIVE requires an actual fresh stream. |
| 4h candles | Yahoo US/India 4h remains unsupported unless genuine aligned 1h aggregation is implemented. 1h is never relabelled as 4h. |
| PostgreSQL | Optional Next.js terminal snapshot store only. Backend market/task/memory stores remain SQLite. |
| Cloudflare D1 | Worker source, migration and contract tests are on this branch. No production D1 deployment or write/read-back is verified. |
| Docker Compose | Backend, supervisor and frontend configuration; production deployment still requires operator approval. |
| Production deployment | Not verified. Local/preview browser and provider evidence must not be represented as a production deployment. |

## Verified commands

Latest local validation on this branch:

```text
PYTHONPATH=backend python -m unittest discover -s backend/tests
1768 tests, OK (skipped=1)

frontend:
  npm test                         16 tests
  npm run test:ui                  170 tests
  npm run typecheck:test           pass
  npm run build                    pass
  npm run test:e2e                 18 Playwright tests

3D terminal:
  npm test                         35 tests
  npm run typecheck                pass
  npm run lint                     pass
  npm run build                    pass

Cloudflare Worker:
  npm test                         13 tests
  npm run typecheck                pass
  npm audit --audit-level=moderate 0 vulnerabilities
```

A production Next.js preview was started against the real FastAPI backend and
exercised in Chromium at desktop and mobile sizes. Evidence:
`docs/external-evidence/phase5-unified-3d-evidence.json` and
`docs/external-evidence/screenshots/phase5-unified-3d.png`.

## Provider connectivity checks (2026-12-08 UTC)

These checks establish actual provider responses in the development
environment. They do not establish licensing, redistribution rights, a
continuously verified production feed, or deployment readiness.

| Provider | Result |
|---|---|
| Binance Spot aggTrade WebSocket | Received a real BTCUSDT trade; buffered snapshot status `live`, source `binance_spot_public_aggTrade`. |
| Binance Spot partial-depth WebSocket | Received real BTCUSDT bid/ask levels; source `binance_spot_public_partialDepth`. |
| OKX public REST | Real funding, open interest, funding history, liquidation and depth responses. All are labelled `HISTORICAL`, not live streams. |
| Hyperliquid public info | Real funding/open-interest response. Open-interest USD is labelled derived from base OI and mark price. |
| Tredye | No Tredye-owned endpoint called. Official data-integrity policy says live prices come from the user's own broker into the browser; Tredye is not a public live exchange feed. |
| Exocharts | Official help documents exchange/data-account connections inside Desktop Pro, not a public Exocharts server market-data API. EULA prohibits reverse engineering; no integration or connectivity claim is made. |
| SiftingIO commodities | Not checked: backend credential unavailable. |

The application returns explicit `UNAVAILABLE` states rather than substituting
synthetic prices when a provider is not attested, fails, or is rate-limited.

## Storage and deployment

See [STORAGE-AND-DEPLOYMENT-CONTRACT.md](STORAGE-AND-DEPLOYMENT-CONTRACT.md)
for the authoritative SQLite/PostgreSQL/D1 responsibilities, multi-source
semantics and deployment gates.

## Known blockers

1. No production Worker/D1 deployment, authenticated production GET, authorized
   POST/read-back or non-zero production row count is verified.
2. No production FastAPI/3D deployment or production browser evidence exists.
3. Exocharts has no established authorized server market-data API. Credential
   presence is not connectivity.
4. Commodity coverage remains credential/attestation-gated.
5. PR #180 must be rebased, reviewed and CI-validated before it can be
   considered for merge; merging remains a separate owner decision.