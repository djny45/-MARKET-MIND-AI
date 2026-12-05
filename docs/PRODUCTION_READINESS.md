# Production Readiness

Evidence-based status for MARKET-MIND-AI. Status vocabulary is restricted to
`NOT STARTED`, `IN PROGRESS`, `BLOCKED`, `VERIFIED`.

Last updated: 2026-12-05 02:48 UTC.

> Important: several fixes below live on unmerged branches. They are not
> production claims. Merging and deployment require explicit authorization.

## Summary

| Area | Status | Evidence / limitation |
| --- | --- | --- |
| Backend runtime | VERIFIED (local) | `get_logger()` 500 root-caused and fixed by constraining `opentelemetry-api<1.46` (`c9c14f12`). Fresh install resolves `1.45.3`; `/api/ready` 200; 1563 tests, 0 failures/errors, 1 skip. Fix not on `main` yet. |
| Backend CI | BLOCKED | PR #160's Backend and Docker Compose failures share the telemetry root cause and were reproduced with `opentelemetry-api 1.46.0`. A local fix is verified, but CI cannot be declared green until `c9c14f12` lands on `main`. |
| Frontend (`frontend/`) | IN PROGRESS | CI Frontend job passes on the `#182` run; no work performed on this app in this cycle. |
| 3D terminal (`landing-pages/motion-ai-3d-terminal`) | VERIFIED (local, narrow fix) | On `fix/terminal-generated-telemetry-labels`, generated agent telemetry is no longer labelled as live; typecheck, lint, production build and 49/49 `verify-terminal` checks pass. 3D shaders/design and research engine untouched. Not merged. |
| Market data — live quotes | BLOCKED | No approved provider ingestion is enabled. The terminal correctly returns `provider-unavailable`; there is no verified live feed. |
| Market data — historical OHLCV | BLOCKED | Historical reads are fail-closed. Provider contract work remains in `#178`/`#180` and is stacked, not merged. |
| Market structure (SMC) research | IN PROGRESS | `#163` adds deterministic, confirmed-pivot-only structure features with explicit `research_only`/`broker_execution=false` output. The 422-vs-400 fixture fix `8093aa13` passes 10 targeted and 1576 full-suite tests locally with 0 failures. `#177` already contains #163's head but not `8093aa13`; `#174` is independent. Not merged. `#176` is a broken duplicate (12-line `main.py` with no imports, wrong 422 contract). |
| Cloudflare Worker | BLOCKED | `#178` (2 unique commits) and `#180` (10 unique commits) both target `feature/market-lab-smc-terminal-panel`; `#180` contains `#178`, and they overlap on `researchBars.ts`. Neither head contains #177's current tip, and neither has GitHub Actions checks — only Vercel/Devin statuses. |
| Cloudflare D1 | BLOCKED | Read/ingestion contract work exists in the stacked pair `#178`→`#180`; no independent end-to-end verification against a real D1 instance was performed, and no CI gate has run on those heads. |
| Agent research | IN PROGRESS | Generated agent metrics remain in the local demo engine, but are now explicitly labelled as generated in the active panels. Producer-backed agent records remain absent; no live/verified claim is made. |
| Security | VERIFIED (local gates) | Trivy fs/config/backend+frontend images clean; `pip-audit` and frontend `npm audit` clean. Terminal `cross-spawn` override raised from vulnerable 7.1.0 to 7.1.1; terminal `npm audit --audit-level=moderate` passes (one low `minimatch` advisory remains below the CI gate). |
| Deployment | BLOCKED | Vercel preview deploys are rate-limited; provider ingestion is absent; no production deployment was independently verified. |

## Verified observations (with limits)

1. **Telemetry incompatibility is real and reproducible.** FastAPI 0.165.1 +
   OpenTelemetry 1.46.0 raises `TypeError` on every ASGI request. The failing
   call is OpenTelemetry's `_logs.get_logger`, not Starlette's logger. With the
   constrained fresh install resolving `opentelemetry-api 1.45.3`, `/api/ready`
   returns HTTP 200 and FastAPI/Starlette smoke routes remain 200.
2. **The terminal fails closed.** With no database and no provider, the built
   terminal renders `NO VERIFIED QUOTE`, all market/agent/signal/scan endpoints
   return explicit unavailable responses with empty payloads, and an unreachable
   PostgreSQL host returns bounded 503 responses rather than hanging or
   fabricating data.
3. **Competing terminal branches are not equivalent.** `#181` retains hard-coded
   price/volatility/volume anchors and lacks server-side quote validation;
   `#182` removes the anchors, adds server-side provenance validation and passes
   the full quality workflow. Preferred base: `#182`.
4. **Binance provenance mismatch is fixed on a stacked branch.** A one-line
   normalizer label mismatch caused the `#167` Backend failure; 18 related tests
   pass after the fix.
5. **The market-structure test failure was a fixture bug, not a code bug.** The
   payload violated `min_length=3`, so schemas returned 422 before the endpoint's
   equal-length check could return 400. With schema-valid arrays, the documented
   400 contract is exercised and the related suite passes.
6. **The active terminal presented generated telemetry as live signals.**
   `CoreTelemetry` showed "Agents online"/"Alpha leaders", `ConsensusBoard` said
   "live signals", and `SignalFeed` said "Live Agent Signals" while all values
   came from the local generated demo snapshot. These labels are now corrected
   on `fix/terminal-generated-telemetry-labels`; the verification harness
   rejects "agents online", "live signals" and "live agent signals"
   case-insensitively and requires a generated-telemetry disclosure.
7. **Compose and security checks pass locally after the dependency fix.**
   `/api/ready` returned 200 with 120/120 bounded requests and no backend host
   ports; Trivy (fs/config/backend image/frontend image), `pip-audit` and
   frontend `npm audit` were clean. Terminal dependency audit was patched to
   remove the high-severity `cross-spawn` advisory.
8. **The #163 Backend failure was an unreachable test path.** Schema validation
   rejected a 2-item array before the endpoint's equal-length check; with
   schema-valid arrays the documented 400 contract is exercised. The fix passes
   10 targeted and 1576 full-suite tests locally. `#176` is a broken duplicate
   with undefined `BaseModel`/`Field`/`model_validator` and the wrong 422
   contract.

## Not yet established

- Verified live market quotes from any provider.
- Verified historical OHLCV ingestion through Worker/D1.
- Fresh end-to-end browser test against a deployed environment with real data.
- A GitHub Actions green run on `main` after the dependency and terminal fixes land.
- Production deployment verification.

## Merge/deploy gate

No branch was merged, force-pushed, deleted or deployed in this cycle. Merging
`fix/backend-otel-telemetry-compat`, `fix/terminal-generated-telemetry-labels`,
`fix/market-structure-mismatch-test`, the terminal consolidation branch, or the
Binance fix requires explicit authorization. PR #181 explicitly depends on PR
#160 (its base is the #160
branch); the 13 overlapping terminal files are listed in
`docs/EXECUTION_LOG.md`.
