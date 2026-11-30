# Production promotion checklist — Motion AI 3D terminal

Last refreshed: 2026-11-30

Scope: promote the verified, read-only demo-mode terminal to
`https://motion-ai-3d-terminal.vercel.app`. **No merge or production promotion
is authorized by this checklist until every release gate below is independently
verified.**

## Current release snapshot

- PR: [#115](https://github.com/djny45/-MARKET-MIND-AI/pull/115)
- Current PR head: `be8db76ffbe2db81fac590f30b5dff9669caf8ac`
- Branch: `feature/motion-ai-3d-terminal`
- Exact-head GitHub Actions run [46346222196](https://github.com/djny45/-MARKET-MIND-AI/actions/runs/46346222196) completed successfully on 2026-11-30. All 8 jobs passed: Backend, Frontend, Real browser responsive tests, Docker Compose integration, Dependency audit, Trivy filesystem security scan, Container image security scan, and Optional Zulip CI notification.
- Exact-head Vercel preview deployment is READY:
  - Deployment ID: `dpl_9vUxKAbiidWJrW6vCgDyE6BvPm8m`
  - URL: [motion-ai-3d-terminal-ogke8fe7u-djny45s-projects.vercel.app](https://motion-ai-3d-terminal-ogke8fe7u-djny45s-projects.vercel.app)
  - Commit: `be8db76ffbe2db81fac590f30b5dff9669caf8ac`
  - Build completed: Next.js production compilation, TypeScript, and static page generation succeeded. npm reported zero vulnerabilities in the installed dependency audit. An ESLint deprecation warning remains informational and did not fail the build.
- Preview remains protected by Vercel Authentication. No bypass or temporary public share link was created. Authenticated maintainer UI/API inspection is still outstanding; READY means build/deployment readiness, not successful end-to-end runtime verification.
- PR #115 is OPEN, non-draft, and mergeable. The current review list contains only COMMENTED reviews; there is no independent formal `APPROVED` review.
- Production deployment has not been promoted or changed. The previously recorded production deployment is stale relative to this PR head.
- Production database configuration remains unverified/unconfigured; no production database provisioning or migration was performed. Intended safe release mode remains explicitly labelled synthetic demo mode.
- No production host or Vercel project settings were changed.

## Hard release gates

1. **Exact-SHA CI:** all required jobs must complete successfully on the final PR head, including Backend, Frontend, browser, Docker Compose, dependency audit, Trivy filesystem, and container-image security.
2. **Independent approval:** obtain a formal GitHub `APPROVED` review from a reviewer other than the PR author. A bot comment or author comment does not satisfy this gate.
3. **Review threads:** resolve all addressed threads only after their regression tests and current-head checks pass.
4. **Vercel preview:** use an authenticated SSO session to inspect the exact-head READY preview. Verify the actual terminal UI and safe demo-mode API responses. Do not use bypasses or temporary public share links.
5. **Promotion checklist:** update this file with authenticated inspection evidence and the exact deployment ID, URL, commit SHA before any promotion.
6. **Merge:** merge only after formal approval and every required check is green on the same commit.
7. **Promotion:** promote only the verified deployment for that merged commit.
8. **Post-promotion verification:** run the command below and require exit code **0**. Any nonzero exit means HOLD and investigate; do not declare production ready.
9. **External public-exposure hardening:** TLS ingress verification, network segmentation, and independent penetration testing remain required before public exposure. See [Public Exposure Hardening](../../docs/PUBLIC-EXPOSURE-HARDENING.md).

## Maintainer promotion procedure — only after all gates pass

1. In Vercel project `motion-ai-3d-terminal`, locate the deployment whose commit SHA exactly matches the approved, fully checked PR merge commit.
2. Confirm its state is READY and authenticate to inspect the protected preview. Check the actual terminal UI and API responses.
3. Confirm Production `DATABASE_URL` remains unset for the demo-mode release. Do not attach a database or run migrations as part of this promotion.
4. Promote that exact deployment to `motion-ai-3d-terminal.vercel.app`. Do not promote a stale deployment.
5. Run:

```bash
cd landing-pages/motion-ai-3d-terminal
node scripts/verify-deployed.mjs https://motion-ai-3d-terminal.vercel.app
```

Required: exit code 0, no boot fallback, full terminal served, explicit
`demo-synthetic` origin, and honest unavailable/unconfigured database health.

## Rollback

- Before promotion, leave the current Production deployment untouched.
- If post-promotion verification fails, reassign the Production domain to the previously serving deployment and record the rollback in release evidence.
- Alternatively, revert the PR #115 merge commit on `main`, allow Vercel Git integration to build the revert, then rerun `verify-deployed.mjs`.
- No database rollback is expected: no production database or schema was modified.

## Explicit HOLD conditions

- Any required check is pending, cancelled, neutral where success is required, or failing on the final SHA.
- No formal independent GitHub approval.
- Authenticated SSO inspection of the exact-head preview is incomplete.
- `verify-deployed.mjs` has not returned exit code 0 after promotion.
- TLS, network segmentation, or independent penetration testing is incomplete before public exposure.

## Gate evidence refresh — 2026-11-30, exact head `be8db76ffbe2db81fac590f30b5dff9669caf8ac`

| Gate | Evidence | State |
| --- | --- | --- |
| Exact-SHA CI | Run [46346222196](https://github.com/djny45/-MARKET-MIND-AI/actions/runs/46346222196), all 8 jobs SUCCESS on exact head | PASS |
| Vercel preview build | Deployment `dpl_9vUxKAbiidWJrW6vCgDyE6BvPm8m`, READY for exact head; Next.js build and TypeScript passed | PASS — build only |
| Authenticated browser/API inspection | Preview is SSO-protected; no bypass/share link used; authenticated UI/API inspection not performed | BLOCKED |
| Independent review | Reviews are COMMENTED only; no independent `APPROVED` review | BLOCKED |
| Production runtime and database | No promotion; production runtime/database readiness not established | HOLD |
| Post-promotion verifier | Not run; no promotion authorized | BLOCKED |
| External public-exposure hardening | TLS ingress, network segmentation, and independent penetration testing still outstanding | BLOCKED |

**Decision: HOLD.** The exact-head CI and preview build gates now pass. Continue only with authenticated maintainer inspection of the protected preview and formal release governance. Do not merge, promote, provision production storage, enable public ingress, or claim production readiness based on a successful build alone.
