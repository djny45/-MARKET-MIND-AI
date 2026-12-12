# Production promotion checklist — Motion AI 3D terminal

Last refreshed: 2026-11-30 (latest-head refresh)

Scope: promote the verified, read-only demo-mode terminal to
`https://motion-ai-3d-terminal.vercel.app`. **No merge or production promotion
is authorized by this checklist until every release gate below is independently
verified.**

## Latest head verification — 2026-11-30

- Current PR head: `6313c60f753d078095eff6b18c986da6c276fe2f` (`docs(agents): restore Claude skill discovery mirror`).
- PR #115 remains OPEN, mergeable, based on `main`; current comparison reports 181 commits, 444 changed files, 73,156 additions and 477 deletions.
- Restored `CLAUDE.md` and `.claude/skills/n8n-workflow-check/SKILL.md` on the feature branch. The portable `.agents` source remains present. This preserves Claude Code discovery compatibility rather than silently dropping it.
- The two commits restoring those files trigger fresh deployment validation. On the latest exact SHA, Vercel reports Motion terminal QUEUED (deployment `dpl_2aPVuBH7gQ9ebwigSLgpiJxNjmzy`), API QUEUED (deployment `dpl_8LbygSYsSPMgQgaLqY2K99DguY2T`), and `market-mind-aii` BLOCKED (`dpl_G1QNqftzNtBo7vtmsxZP1bZHGTLz`). Do not treat prior READY builds as proof for this SHA.
- GitHub Actions exact-head run lookup has not yet returned a PR-triggered run for this SHA. Exact-head CI is therefore PENDING until a run is visible and all required jobs pass.
- Current review list contains COMMENTED reviews only; no independent formal `APPROVED` review exists. The three previously recorded review threads are marked resolved, but two are outdated and their fixes still need to remain covered by current-head CI.
- No merge, production promotion, project unpause, database provisioning, or Vercel protection change has been performed.

## Current release snapshot

- PR: [#115](https://github.com/djny45/-MARKET-MIND-AI/pull/115)
- Verified implementation baseline: `99671df0d408a5c42e424466b264ca238a01b34c` (the follow-up commit `f06f763` only refreshes this checklist; the final PR head must still receive exact-head CI and preview verification).
- Branch: `feature/motion-ai-3d-terminal`
- Exact-head CI run `46348430717` is complete with all 8 jobs successful on `99671df0d408a5c42e424466b264ca238a01b34c`.
- Exact-head Motion terminal preview `dpl_FEVkB7XBSkbD3knbioez7urSE1pm` is READY at [motion-ai-3d-terminal-33evpxwbp-djny45s-projects.vercel.app](https://motion-ai-3d-terminal-33evpxwbp-djny45s-projects.vercel.app); API preview `dpl_ABhqimy1gfagWvfju1nTKGbYe2f2` is also READY. The two paused Vite projects remain BLOCKED, not build failures caused by this terminal app.
- Connected GitHub integration returned HTTP 403 for branch-protection inspection; the repository owner must verify whether the paused-project Vercel contexts are required status checks in GitHub Settings.
- Exact-head GitHub Actions run [46348430717](https://github.com/djny45/-MARKET-MIND-AI/actions/runs/46347096788) completed successfully. All 8 jobs passed: Backend, Frontend, Real browser responsive tests, Docker Compose integration, Dependency audit, Trivy filesystem security scan, Container image security scan, and Optional Zulip CI notification.
- Exact-head Vercel preview deployment is READY:
  - Deployment ID: `dpl_FEVkB7XBSkbD3knbioez7urSE1pm`
  - URL: [motion-ai-3d-terminal-33evpxwbp-djny45s-projects.vercel.app](https://motion-ai-3d-terminal-2hxkke9s4-djny45s-projects.vercel.app)
  - Commit: `8193e774376fcf6fcf353535f4ef4c4c60d58d35`
  - Build completed: `npm ci`, Next.js 16.4.6 production build, TypeScript, and static page generation. npm reported zero vulnerabilities. Informational warnings remain for deprecated/unsupported `eslint@9.39.4` and Node's experimental SQLite feature.
- Preview remains protected by Vercel Authentication. No bypass or temporary public share link was created. Authenticated maintainer UI/API inspection is still outstanding; READY means build/deployment readiness, not successful end-to-end runtime verification.
- PR #115 is OPEN, non-draft, and mergeable. The current review list contains only COMMENTED reviews; there is no independent formal `APPROVED` review.
- Scope review is an additional blocker: PR metadata reports 179 commits, 444 changed files, 73,156 additions and 477 deletions. GitHub comparison of `main` to `feature/motion-ai-3d-terminal` reports 181 commits ahead, 0 behind, with merge base `1a13bfe28974ebdf2877ba0180889122aeafd7e0`. The PR description's historical `e5e06623` base note does not describe the current comparison; the live PR base is `main`. Review the complete diff and intended deletions/additions before merge; a green build does not establish that this broad change set is appropriately scoped.
- The feature branch now restores `CLAUDE.md` and `.claude/skills/n8n-workflow-check/SKILL.md`. The portable `.agents` source remains authoritative. The `.claude/skills/n8n-workflow-check/README.md` deletion is still present and should be confirmed intentional during full-diff review.
- The exact-head Vercel preview lookup confirms `market-mind-ai` (`dpl_4q6HCnpstohAcdcPz4SKj7emUN74`) and `market-mind-aii` (`dpl_2x7LE6sRELTJjAFouSyrcjiHYYdZ`) are BLOCKED because both projects are paused. The Motion terminal (`dpl_FEVkB7XBSkbD3knbioez7urSE1pm`) and API (`dpl_ABhqimy1gfagWvfju1nTKGbYe2f2`) previews are READY. The combined GitHub status reports failure for the two paused projects. Do not unpause projects or treat their statuses as harmless without owner review.
- Production deployment has not been promoted or changed. The previously recorded production deployment is stale relative to this PR head.
- Production database configuration remains unverified/unconfigured; no production database provisioning or migration was performed. Intended safe release mode remains explicitly labelled synthetic demo mode.
- No production host or Vercel project settings were changed.

## Hard release gates

1. **Exact-SHA CI:** all required jobs must complete successfully on the final PR head, including Backend, Frontend, browser, Docker Compose, dependency audit, Trivy filesystem, and container-image security.
2. **Full-diff scope review:** inspect all changed files and commits, verify the actual base relationship, and explicitly account for the 444-file scope and the remaining n8n adapter README deletion.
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
- The 444-file full-diff scope and base relationship have not been reviewed.
- The Claude/n8n adapter deletions have not been confirmed as intentional.
- No formal independent GitHub approval.
- Authenticated SSO inspection of the exact-head preview is incomplete.
- Required Vercel status contexts remain failing or their relevance to branch protection is unresolved.
- `verify-deployed.mjs` has not returned exit code 0 after promotion.
- TLS, network segmentation, or independent penetration testing is incomplete before public exposure.

## Gate evidence refresh — 2026-11-30, verified implementation baseline `99671df0d408a5c42e424466b264ca238a01b34c`

| Gate | Evidence | State |
| --- | --- | --- |
| Exact-SHA GitHub Actions | Run [46348430717](https://github.com/djny45/-MARKET-MIND-AI/actions/runs/46348430717), all 8 jobs SUCCESS on `99671df` | PASS |
| Motion Vercel preview build | Deployment `dpl_FEVkB7XBSkbD3knbioez7urSE1pm`, READY for `99671df`; authenticated runtime inspection remains outstanding | PASS — build only |
| Other Vercel status contexts | `market-mind-ai` and `market-mind-aii` are BLOCKED because their projects are paused; Motion and API are READY | OWNER REVIEW REQUIRED |
| Full-diff scope | 179 commits ahead, 0 behind `main`; 446 changed files, 73,153 additions, 513 deletions; merge base `1a13bfe28974ebdf2877ba0180889122aeafd7e0`; deleted adapter files need explicit review | BLOCKED |
| Authenticated browser/API inspection | Preview is SSO-protected; no bypass/share link used; authenticated UI/API inspection not performed | BLOCKED |
| Independent review | Reviews are COMMENTED only; no independent `APPROVED` review | BLOCKED |
| Production runtime and database | No promotion; production runtime/database readiness not established | HOLD |
| Post-promotion verifier | Not run; no promotion authorized | BLOCKED |
| External public-exposure hardening | TLS ingress, network segmentation, and independent penetration testing still outstanding | BLOCKED |

**Decision: HOLD.** The verified implementation baseline passes all 8 CI jobs and the Motion preview is READY, but the full PR scope, paused-project Vercel contexts, authenticated preview inspection, and formal review remain unresolved. The subsequent checklist-only commit still requires its own exact-head CI and preview check. Do not merge, promote, provision production storage, enable public ingress, or claim production readiness based on a successful build alone.


## Latest-head release decision — 2026-11-30

**Decision: HOLD.** Compatibility restoration is committed, but the new exact head `6313c60` has not yet completed its GitHub Actions run or Vercel preview builds. The prior all-green CI and READY preview evidence belongs to earlier SHAs and must not be carried forward. The API and Motion previews are queued; one Vite project is blocked because it is paused. Continue only with non-production validation until exact-head checks complete and the remaining approval, SSO inspection, scope review, and public-exposure gates are addressed.
