# Final Integration Readiness Phase — Evidence Report

Post-validation update: [POST_VALIDATION_READINESS.md](./POST_VALIDATION_READINESS.md).

Date: 2026-12-05 11:20 UTC. Scope: local verification only. No merge, push,
deployment, secret modification or production configuration change occurred.

## Exact commits and remote status

| Item | SHA | Status |
| --- | --- | --- |
| Integration HEAD | `fdb21b999bde6031246bcb5132313c5187829d56` | Local-only branch `integration/recovery-2026-12-05`; no remote branch |
| Market-data code fix | `68b7fd81` | Ancestor of HEAD; only code change in this recovery slice |
| D1 branch (local) | `1d95f604ce1d6d14a95a9422ea1f19631efd5236` | `fix/d1-test-import-node26`, not pushed |
| D1 test fix | `f429a0ad` | Ancestor of D1 branch; import fix + Node 26 regression |
| PR #178 head | `334382ed94960b9bbc6a9264b2190978b856acd1` | Matches `origin/fix/cloudflare-d1-history-bridge` |
| PR #180 head | `ca026d2d5a308afe14f306483791fb4d9af06152` | Matches `origin/fix/cloudflare-d1-history-contract` |
| PR #182 head | `45aa8ce7dd12e750728fbeb3df26a04bb1bebef7` | Independent terminal fail-closed baseline; local CI evidence only |

## PR #178 / #180 review

- `334382ed` is an ancestor of `ca026d2d`; #180 contains #178. They are a
  stack, not independent duplicate work. Merging both independently would
  reapply the same history.
- #180 changes six files relative to #178 (`.env.example`, README,
  `research-bars/route.ts`, `ResearchBarStrip.tsx`, `researchBars.test.ts`,
  `researchBars.ts`; +376/−186). It rewrites the bridge from the FastAPI
  contract to the approved Cloudflare Worker/D1 contract.
- Both PRs are OPEN DRAFTs with base `feature/market-lab-smc-terminal-panel`
  (#177's branch), `CLEAN`/`MERGEABLE` state, Vercel PASS and Devin PASS, but
  no GitHub Actions checks on their heads. The #177 branch has later commits
  not contained in either D1 head.
- The local D1 branch is four files ahead of #180: import `.ts` fix, Node 26
  regression test, `test:d1`/`test:d1:node26` scripts, and README command fix.
  It has not been pushed, so PR #180 is not yet merge-ready.
- No PR was merged, closed, rebased or pushed.

## Cloudflare D1 audit

### Authentication and configuration
- `MARKET_MIND_HISTORY_API_URL` must be HTTPS and the exact approved host
  `market-mind-research-api.market-mind-research.workers.dev`.
- `MARKET_MIND_API_TOKEN` is the separate server-side bearer token for the
  FastAPI backend only; the history Worker is expected to reject it (verify
  against the deployed Worker).
- `MARKET_MIND_HISTORY_API_TOKEN` is the dedicated server-side bearer token
  matching the Worker's `API_TOKEN`; never a `NEXT_PUBLIC_*` variable.
- `MARKET_MIND_INGEST_TOKEN` is a separate server-only token required by the
  Next.js POST ingestion route via `x-market-mind-ingest-token`.
- `DATABASE_URL` is terminal PostgreSQL/Drizzle, distinct from D1.
- All five variables were **unset** locally; no value was read or printed.

### Ingestion, schema and failure handling
- GET is the normal read path; POST is explicit ingestion with token gating.
- An empty response is `available:false`, `bars:[]`, and is not treated as a
  network failure. The client cannot prove physical row count because it
  derives the empty message after filtering bars and does not inspect the
  Worker `count`.
- No tracked Worker source, Wrangler config, D1 binding, database ID/name,
  `research_ohlcv_bars` DDL or D1 migration exists. Only the terminal's
  PostgreSQL Drizzle migration is tracked.
- PR #180's POST route has no application-level rate limit or user/session
  authorization; those remain operator/deployment controls.
- No real D1 query, Worker response, row count or ingestion was executed.
  Zero rows is expected before ingestion but unverified as a fact.

## Secure operator checklist (no secret values)

1. Create/rotate `API_TOKEN` in the Cloudflare Worker dashboard; store it only
   in the Worker secret store. Do not echo or commit it.
2. Add the matching bearer credential as a Vercel encrypted environment
   variable named `MARKET_MIND_HISTORY_API_TOKEN`. Keep `MARKET_MIND_API_TOKEN`
   for FastAPI routes only. Never expose either through client-side variables
   or logs.
3. Set `MARKET_MIND_HISTORY_API_URL` to the approved HTTPS Worker base only.
4. Keep `MARKET_MIND_INGEST_TOKEN` unset until ingestion is intentionally
   enabled; then store a distinct high-entropy value as a server-only Vercel
   secret and restrict who can call the POST route.
5. Apply Vercel Firewall/rate limiting in front of the POST route; the
   application has no app-level limiter or user authorization there.
6. Verify with one authenticated GET to the Worker; 200 with valid bars proves
   persisted reads, empty result proves empty read for that scope, 401/403
   proves auth failure, DNS/404/5xx proves nothing about rows.
7. Only after approval, perform one authorized POST ingestion; then verify a
   non-zero D1 row count and repeat the GET. Record operator identity and
   request ID; never record token values.
8. Rotate tokens after verification if they were exposed to any shell history
   or shared channel.

## Terminal data provenance

- The current `researchBars.ts` is the Cloudflare D1 bridge: it reads stored
  historical observations through the approved Worker and requires
  `MARKET_MIND_HISTORY_API_TOKEN`. It does not use `MARKET_MIND_RESEARCH_DB`,
  local SQLite or generated prices. GET is read-only; POST is explicit
  operator-authorized ingestion.
- Fail-closed routes return explicit unavailable data and basic research-bar
  provenance; `verify-terminal.mjs` confirms no fabricated prices or unverified
  records. It is not a full D1 row/OHLCV authenticity verifier. Generated agent
  metrics are labelled generated throughout.
- Verification on `fdb21b99`: `verify-terminal.mjs` all checks PASS;
  `verify-unreachable-db.mjs` all checks PASS; browser 9/9 PASS.
- No code change was needed; no 3D shader, research engine or live-price claim
  was altered.

## Feed validation (separate)

| Feed | Source branch / commit | Exact command | Result |
| --- | --- | --- | --- |
| Yahoo Finance | integration `fdb21b99` | targeted unittest on `test_yahoo_finance_adapter`, `test_yahoo_historical_api` | **8 OK** |
| Binance public | stacked local branch `b3a9d8f1` (isolated worktree, removed) | `unittest discover -p 'test_binance_public*.py'` | **18 OK** |

Binance modules are not present in the current integration tree; the passing
evidence is from the stacked fix branch, explicitly not claimed as integration
code. No fabricated feed data was introduced.

## Timestamp / staleness / attribution / failure tests

Targeted suite at `fdb21b99` covering market-data contract, quote contract,
four-market bars, provider adapters, terminal assembly/API, resilience and
validation modules: **129 tests OK**. These cover timezone-aware timestamps,
status-aware stale detection, source/provider attribution, unavailable rows,
malformed payloads and API failure containment.

## Full validation at `fdb21b99`

| Gate | Result |
| --- | --- |
| Backend full suite | **1,575 run, 0 failures, 0 errors, 1 skipped** |
| Frontend | **10/10** unit, **164/164** UI, build and typecheck PASS |
| Browser | **9/9** Playwright responsive checks |
| 3D terminal | lint/typecheck/build previously PASS; both verification scripts PASS now |
| Security | `pip-audit` 0, `npm audit` 0, Trivy config 0, Trivy fs 0 findings |
| Docker Compose | `/api/ready` HTTP 200, 120/120 load requests, error rate 0, clean teardown |
| D1 exact command (D1 branch `1d95f604`) | previously **8/8 PASS**; no code changed since |
| D1 Node 26 regression | previously **1/1 PASS**; no code changed since |
| Doc links | 95 files checked, all relative links resolve |

## Unresolved blockers and owner-only actions

1. PR lifecycle: #178/#180 stacked drafts and #182 require owner decisions;
   no merge/close/rebase was performed.
2. D1: real Worker secret, authenticated GET, authorized POST ingestion,
   non-zero row count and schema/binding verification remain operator-only.
3. External gates: TLS/ingress, independent security review, production-scale
   recovery evidence and any public deployment remain unauthorized.
4. Integration and D1 branches are local-only; no CI run on their exact heads
   is claimed.

## Conclusion

All locally executable validation is complete and passing. The repository is
**not production ready** until the owner-only Cloudflare, PR and independent
security gates are verified. No fabricated live data, weakened test, wallet
signing, broker execution, merge, push or deployment occurred.
