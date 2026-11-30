# Production promotion checklist — Motion AI 3D terminal

Last refreshed: 2026-11-30

Scope: promote the verified, read-only demo-mode terminal to
`https://motion-ai-3d-terminal.vercel.app`. **No merge or production promotion
is authorized by this checklist until every release gate below is independently
verified.**

## Current release snapshot

- PR: [#115](https://github.com/djny45/-MARKET-MIND-AI/pull/115)
- Current PR head: `8193e774376fcf6fcf353535f4ef4c4c60d58d35`
- Branch: `feature/motion-ai-3d-terminal`
- Exact-head GitHub Actions run [46347096788](https://github.com/djny45/-MARKET-MIND-AI/actions/runs/46347096788) completed successfully. All 8 jobs passed: Backend, Frontend, Real browser responsive tests, Docker Compose integration, Dependency audit, Trivy filesystem security scan, Container image security scan, and Optional Zulip CI notification.
- Exact-head Vercel preview deployment is READY:
  - Deployment ID: `dpl_DU35sVPxFAqzGgJgrxgM2rY6T8tL`
  - URL: [motion-ai-3d-terminal-2hxkke9s4-djny45s-projects.vercel.app](https://motion-ai-3d-terminal-2hxkke9s4-djny45s-projects.vercel.app)
  - Commit: `8193e774376fcf6fcf353535f4ef4c4c60d58d35`
  - Build completed: `npm ci`, Next.js 16.4.6 production build, TypeScript, and static page generation. npm reported zero vulnerabilities. Informational warnings remain for deprecated/unsupported `eslint@9.39.4` and Node's experimental SQLite feature.
- Preview remains protected by Vercel Authentication. No bypass or temporary public share link was created. Authenticated maintainer UI/API inspection is still outstanding; READY means build/deployment readiness, not successful end-to-end runtime verification.
- PR #115 is OPEN, non-draft, and mergeable. The current review list contains only COMMENTED reviews; there is no independent formal `APPROVED` review.
- Scope review is an additional blocker: the PR currently reports 446 changed files and carries a broad set of earlier platform changes in addition to the terminal. The PR description says it was created from an earlier base, while the live PR metadata reports `main` as its base. Review the complete diff and intended deletions/additions before merge; a green build does not establish that this broad change set is appropriately scoped.
- The diff includes removal of `.claude/skills/n8n-workflow-check/README.md`, `.claude/skills/n8n-workflow-check/SKILL.md`, and `CLAUDE.md`. Confirm these deletions are intentional and that the portable `.agents` source remains sufficient.
- Combined commit status also reports failed Vercel statuses for the separate `market-mind-ai` and `market-mind-aii` projects, while the Motion terminal and API Vercel statuses are successful. Treat those failed statuses as unresolved integration/deployment signals; do not misreport every status context as green.
- Production deployment has not been promoted or changed. The previously recorded production deployment is stale relative to this PR head.
- Production database configuration remains unverified/unconfigured; no production database provisioning or migration was performed. Intended safe release mode remains explicitly labelled synthetic demo mode.
- No production host or Vercel project settings were changed.

## Hard release gates

1. **Exact-SHA CI:** all required jobs must complete successfully on the final PR head, including Backend, Frontend, browser, Docker Compose, dependency audit, Trivy filesystem, and container-image security.
2. **Full-diff scope review:** inspect all changed files and commits, verify the actual base relationship, and explicitly account for the 446-file scope and the Claude/n8n adapter deletions.
3. **Independent approval:** obtain a formal GitHub `APPROVED` review from a reviewer other than the PR author. A bot comment or author comment does not satisfy this gate.
4. **Review threads:** resolve all addressed threads only after their regression tests and current-head checks pass.
5. **Vercel preview:** use an authenticated SSO session to inspect the exact-head READY preview. Verify the actual terminal UI and safe demo-mode API responses. Do not use bypasses or temporary public share links.
6. **Promotion checklist:** update this file with authenticated inspection evidence and the exact deployment ID, URL, commit SHA before any promotion.
7. **Merge:** merge only after formal approval and every required check is green on the same commit. Resolve failed required status contexts; do not assume unrelated Vercel failures are harmless without confirming branch-protection requirements and project intent.
8. **Promotion:** promote only the verified deployment for that merged commit.
9. **Post-promotion verification:** run the command below and require exit code **0**. Any nonzero exit means HOLD and investigate; do not declare production ready.
10. **External public-exposure hardening:** TLS ingress verification, network segmentation, and independent penetration testing remain required before public exposure. See [Public Exposure Hardening](../../docs/PUBLIC-EXPOSURE-HARDENING.md).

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
- The 446-file full-diff scope and base relationship have not been reviewed.
- The Claude/n8n adapter deletions have not been confirmed as intentional.
- No formal independent GitHub approval.
- Authenticated SSO inspection of the exact-head preview is incomplete.
- Required Vercel status contexts remain failing or their relevance to branch protection is unresolved.
- `verify-deployed.mjs` has not returned exit code 0 after promotion.
- TLS, network segmentation, or independent penetration testing is incomplete before public exposure.

## Gate evidence refresh — 2026-11-30, exact head `8193e774376fcf6fcf353535f4ef4c4c60d58d35`

| Gate | Evidence | State |
| --- | --- | --- |
| Exact-SHA GitHub Actions | Run [46347096788](https://github.com/djny45/-MARKET-MIND-AI/actions/runs/46347096788), all 8 jobs SUCCESS on exact head | PASS |
| Motion Vercel preview build | Deployment `dpl_DU35sVPxFAqzGgJgrxgM2rY6T8tL`, READY for exact head; Next.js build and TypeScript passed | PASS — build only |
| Other Vercel status contexts | `market-mind-ai` and `market-mind-aii` report failure; Motion and API report success | REVIEW REQUIRED |
| Full-diff scope | 446 changed files; earlier platform commits included; base relationship and deleted adapter files need explicit review | BLOCKED |
| Authenticated browser/API inspection | Preview is SSO-protected; no bypass/share link used; authenticated UI/API inspection not performed | BLOCKED |
| Independent review | Reviews are COMMENTED only; no independent `APPROVED` review | BLOCKED |
| Production runtime and database | No promotion; production runtime/database readiness not established | HOLD |
| Post-promotion verifier | Not run; no promotion authorized | BLOCKED |
| External public-exposure hardening | TLS ingress, network segmentation, and independent penetration testing still outstanding | BLOCKED |

**Decision: HOLD.** Exact-head GitHub Actions and the Motion preview build pass, but the full PR scope, failed Vercel status contexts, authenticated preview inspection, and formal review remain unresolved. Do not merge, promote, provision production storage, enable public ingress, or claim production readiness based on a successful build alone.
