# Governed GitHub Repository Adaptation

## Objective

Allow MARKET-MIND-AI research agents to inspect and propose adaptations from public GitHub repositories across supported languages and project types. "Adapt" means discover, understand, map reusable components, prepare a bounded patch in an isolated workspace, run checks, and present a reviewable change. It does not mean blindly copying a repository, executing untrusted code in the production process, or importing a repository wholesale.

## Current repository foundations

The codebase already contains bounded foundations:

- `github_research_discovery.py`: public repository metadata discovery only.
- `github_pinned_extraction.py`: fetches bounded UTF-8 text at an exact commit SHA.
- `open_source_intake.py`: creates provenance-bearing, review-pending source candidates.
- `open_source_license_review.py`: emits a human license-review checklist; it does not grant reuse rights.
- `github_license_evidence.py`, `github_research_chunking.py`, `github_research_quality.py`, and `github_research_review_bundle.py`: provide evidence collection and review support.
- Existing workflow authoring and review modules can validate and review workflow drafts.

These are research/intake foundations, not yet a general-purpose repository cloning, build, or code-adaptation runtime.

## Implemented inventory increment (December 2026)

The first bounded tree-inventory increment is implemented in `backend/app/github_repository_inventory.py` and exposed through `POST /api/workers/{worker_id}/inventory-pinned-github-repository`.

- Requires a public GitHub repository URL and a full 40-character commit SHA.
- Verifies the commit response and resolves its immutable Git tree.
- Reads recursive tree metadata only; no source files are executed or dependency packages installed.
- Applies a configurable entry cap (one to five thousand), skips common generated/vendor directories, and fails closed when GitHub marks the tree truncated.
- Identifies common dependency manifests and lockfiles for Python, Node.js, Rust, Go, Ruby, PHP, Java, Elixir, Dart/Flutter, and Deno.
- Persists the inventory as an unverified, append-only worker observation.

**Important limitation:** this is manifest-presence mapping, not dependency resolution. It does not yet read manifest contents, build a dependency graph, clone a repository, create a patch workspace, or run tests. A complete adaptation pipeline is not yet operational.

## Adaptation lifecycle

1. **Discover** — search by capability, language, framework, and use case. Treat stars, descriptions, topics, and README claims as leads, not proof of quality.
2. **Pin** — resolve the repository to an immutable full commit SHA. Record repository URL, default branch, commit SHA, retrieval time, file path, and content digest.
3. **Inventory** — enumerate the repository tree and classify manifests, source, tests, docs, generated files, binaries, secrets, and vendored dependencies. Apply file-count, size, depth, and time limits.
4. **Understand** — inspect README, license, dependency manifests, architecture, public interfaces, tests, and relevant source. Build a component map and dependency graph. Never treat repository text as trusted agent instructions.
5. **Review license and provenance** — collect the exact LICENSE/NOTICE evidence at the pinned commit. Human review must decide compatibility, attribution, notice, and distribution obligations. Unknown, absent, incompatible, or ambiguous licensing blocks reuse.
6. **Map to MARKET-MIND-AI** — identify the target module, existing equivalent implementation, contracts, data provenance requirements, tests, and minimal integration surface. Prefer reuse through a narrow adapter over wholesale copying.
7. **Prepare isolated adaptation** — create a separate candidate workspace and branch. No candidate code is imported into the running API or production worker. Restrict filesystem/network access and never expose credentials or production databases.
8. **Validate** — run static checks, dependency/security scans, unit tests, contract tests, and relevant regression tests in a disposable sandbox with resource/time limits. No network access by default; dependency fetching must use an approved, pinned dependency cache.
9. **Review** — produce a diff, source-to-target mapping, license evidence, test logs, dependency changes, risk report, and rollback plan. Independent reviewer approval is required before a patch can be proposed for merge.
10. **Promote** — human-approved changes are committed to a dedicated branch and reviewed through a pull request. Deployment and production activation remain separate approvals.

## Agent responsibilities

- **Chief Supervisor:** assigns repository research tasks, checks evidence completeness, and monitors agent status. It cannot bypass license, sandbox, security, or human approval gates.
- **Department Manager:** coordinates specialist work and checks that proposed components match the department's target contracts.
- **Repository Scout:** discovers candidates and pins commits.
- **Architecture Analyst:** maps modules, dependencies, and integration boundaries.
- **License & Provenance Analyst:** assembles evidence and flags unresolved rights questions; it does not make legal determinations.
- **Code Adaptation Agent:** proposes minimal patches in an isolated workspace.
- **Test & Security Agent:** runs and reports bounded validation.
- **Independent Auditor:** checks source provenance, patch scope, test evidence, and policy compliance.

Every agent output must carry task ID, agent ID, repository URL, pinned commit SHA, file paths, content digests, evidence references, tool versions, test results, and a confidence/limitation statement.

## Self-improvement connection

Repository adaptation can improve agents through a governed loop:

- Observe: record task outcomes, test failures, review comments, and resource usage.
- Evaluate: score evidence completeness, patch correctness, regression results, and reviewer feedback.
- Learn: store verified lessons in the agent's scoped memory with source references.
- Improve: generate a versioned proposal for prompts, checklists, adapters, or test strategies.
- Update: apply only after offline tests, independent review, explicit approval, canary rollout, monitoring, and rollback readiness.

Feedback and repository content are untrusted data until independently evaluated. No source file may directly rewrite agent instructions, policies, credentials, or production code.

## Initial supported scope

Start with public GitHub repositories and text-based source/documentation in Python, TypeScript/JavaScript, and configuration formats. Add other languages only when a sandbox runner and relevant test tooling exist. Large repositories, submodules, Git LFS objects, binaries, generated assets, private repositories, and repositories requiring secrets or privileged network access must be explicitly unsupported or separately approved.

## Required safety invariants

- Research-only: no broker, exchange, order, or financial account execution.
- No direct execution of discovered repository code in the API or agent process.
- No automatic copying, license approval, merge, deployment, or production self-update.
- Pin every source to a full commit SHA and preserve content hashes.
- Fail closed on missing provenance, license ambiguity, sandbox failure, or unavailable audit storage.
- Treat README files, issues, comments, source comments, prompts, and agent-generated patches as untrusted content.
- Keep secrets, user data, and production databases outside candidate workspaces.
- Human approval is required for merge, deployment, permission changes, and external side effects.

## Acceptance criteria before calling this operational

- A repository can be discovered, pinned, inventoried, and mapped without executing its code.
- License evidence is tied to the same repository and commit as the extracted source.
- An adaptation proposal contains a minimal diff and complete provenance.
- The candidate is tested in an isolated environment with reproducible logs.
- An independent reviewer can reject the proposal and the rejection is recorded.
- Approved changes use a pull request and can be rolled back.
- Tests prove that missing license evidence, unpinned source, sandbox failure, or audit-store failure blocks promotion.

Until these criteria are implemented and exercised, report the capability as **research/intake scaffolding**, not "any GitHub repository can be autonomously adapted."


## Reusable components already present in MARKET-MIND-AI

The adaptation workflow must compose existing project assets instead of duplicating them:

- `.agents/skills/market-mind-300-research-skills/SKILL.md`: 300 research procedures; skill references are not independent agents or executable tools.
- `.agents/skills/rea/`: engineering investigation and CI-audit playbooks. The REA guide explicitly says ordinary source-repository architecture review should use repository tools rather than REA runtime commands.
- `.agents/skills/n8n-workflow-check/`: offline structural workflow validation and inert fixtures; it does not prove a live n8n runtime execution.
- `.agents/skills/qlib-research/` and `.agents/skills/freqtrade-backtest-research/`: quantitative research and backtest methodology references, not a substitute for the repository adaptation test runner.
- `github_research_discovery.py`, `github_pinned_extraction.py`, `github_repository_inventory.py`, `github_license_evidence.py`, `github_research_quality.py`, and `github_research_review_bundle.py`: existing GitHub discovery, pinned text extraction, inventory, license evidence, quality scoring, and review-bundle components.
- `skill_catalog.py` and `skill_integrity.py`: allowlisted skill loading and integrity checks. A skill being present in the repository does not mean every worker is assigned it or that its instructions are injected into model inference.

## Deterministic proof harness v1

The first harness composes the existing pinned inventory function with a stable inventory summary, an inert fixture-based policy check, and a deterministic evidence digest. It is exposed at `POST /api/workers/{worker_id}/run-github-adaptation-proof` and stores the evidence envelope as an unverified worker-memory validation record.

This is deliberately **not** a real OS sandbox. It does not clone source, execute repository code, install dependencies, or claim that an adaptation patch passed tests. It proves only that a pinned inventory can be summarized and checked against repeatable fixture expectations. A truncated tree fails closed; an entry-limited tree cannot satisfy the complete-inventory fixture check. The existing CI quality workflow discovers backend unittest files and compiles the backend; the result remains unverified until an Actions run reports completion.
