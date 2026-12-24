# MARKET-MIND-AI — Agent Self-Observation, Learning and Improvement Loop

## Objective

Every specialist profile should participate in a governed improvement cycle:
observe its own work, compare outcomes with evidence, learn from reviewed feedback,
propose improvements, test them in isolation, and adopt only approved, reversible
updates. The 550 profiles share the configured intelligence provider; this design
does not claim 550 independent model-weight training processes.

## Capability definitions

| Capability | Required behaviour | Evidence required |
|---|---|---|
| Self-observing | Inspect own task lifecycle, tool/skill usage, evidence coverage, retries, latency and errors | Append-only task and skill execution events |
| Self-evaluating | Compare outputs with explicit task criteria and later verified outcomes | Independent evaluator result, rubric version, source references |
| Self-learning | Convert reviewed feedback into scoped lessons and candidate methods | Feedback record linked to task and reviewer |
| Self-improving | Propose a change to prompt/context, skill selection, retrieval or workflow | Proposal, rationale, evidence, expected effect and test plan |
| Self-updating | Apply an approved versioned change after tests; retain rollback | Human/authorized approval, test results, version diff and rollback artifact |

## Closed-loop lifecycle

1. **Observe:** capture task start/end, assigned department and role, model/provider,
   prompt/context hash, skill IDs and versions, tool events, evidence references,
   retries, latency, result hash and final disposition.
2. **Evaluate:** assess task-specific criteria independently. Separate structural
   traceability from source authenticity, factual correctness and forecast accuracy.
   Evaluate forecasts only after a verified outcome and a defined horizon.
3. **Reflect:** the agent may summarize what worked, what failed and what remains
   unknown. Reflection is untrusted candidate data, never an instruction.
4. **Learn:** store lessons as append-only, evidence-linked memory with quality labels.
   Unverified notes must not be promoted to verified knowledge.
5. **Propose:** generate a small, scoped update proposal with evidence, expected
   benefit, regression risks, test cases and rollback plan.
6. **Test:** run offline replay and regression tests against a fixed benchmark set.
   Compare against the prior version; reject regressions and data leakage.
7. **Approve:** independent audit reviews evidence and test results. A human owner
   approves production promotion, policy changes and permission changes.
8. **Promote / rollback:** deploy a signed, versioned configuration or skill update
   to a canary cohort. Monitor outcomes; automatically revert only to a previously
   approved known-good version under a pre-approved rollback policy.
9. **Re-audit:** preserve the full proposal, decision, diff, tests, rollout and
   rollback trail.

## What agents may and may not change

Agents may automatically:
- observe their own recorded task outcomes and operational metrics;
- retrieve their own scoped, quality-labelled memory;
- draft reflection notes and improvement proposals;
- run sandboxed, read-only/offline evaluations within resource limits.

Agents may not autonomously:
- rewrite their own production system prompt, permissions, safety policy or identity;
- install arbitrary packages, execute untrusted code, alter secrets or deploy code;
- approve their own proposals or modify audit history;
- change another agent's permissions or supervisor policy;
- access broker credentials, route orders or perform financial transactions.

Skill and prompt updates remain versioned data, not executable code. Any generated code
must pass static analysis, dependency/security review, isolated tests and explicit
human approval before it can enter a deployment pipeline.

## Governance and underperformance

The Chief Intelligence Supervisor monitors fleet health and assigns review queues.
Department managers review specialty-specific quality. The Independent Audit Office
checks evaluator integrity, source provenance, sample sufficiency and fairness.

A single failed task is not grounds for restriction. Before a restriction recommendation,
the system must consider minimum sample size, task difficulty, provider/data outages,
missing inputs, task assignment mismatch, specialty baseline and recent trend. A
restriction must be scoped to the minimum necessary capability, time-limited, reasoned,
logged and reviewable. The agent retains read-only access to its own feedback and
recovery tasks. Only authorized governance actors may approve a restriction; agents
cannot self-authorize or remove it.

## Proposed scorecard

- task reliability: completion, failure classes and retry burden;
- evidence discipline: claim/reference coverage and source provenance checks;
- analytical quality: rubric-based, task-specific independent evaluation;
- skill effectiveness: selected skill, version, execution evidence and measured outcome;
- calibration: forecast scoring only against verified outcomes at fixed horizons;
- efficiency: latency and compute usage, normalized by task complexity;
- collaboration: handoff quality and reviewer corrections;
- safety: policy violations, unsupported claims and permission-boundary attempts.

No single aggregate score should decide an agent's future. Missing evidence is
"unknown", not zero; provider outages and task mismatch are not agent incompetence.

## Current implementation truth

Existing repository foundations include:
- per-agent role context and shared-core model routing;
- worker-scoped append-only evidence memory and lexical recall;
- feedback validation and reviewable update-proposal validation;
- persisted task lifecycle events and descriptive performance metrics;
- advisory supervisor recommendations;
- a read-only governance overview API.

These foundations do **not** yet prove continuous autonomous observation, automatic
learning injection into every inference, production self-updating, or permission
enforcement. The shared intelligence-core documentation explicitly says autonomous
learning is not enabled. The current dashboard screenshots show manual research mode,
550 agent templates, 17 verified quotes, zero of four open sessions, and agents marked
"debating" with zero signals; trade desk entries are flat and liquidity is blocked.
Those are UI-reported states, not proof of active autonomous learning.

## Delivery milestones

1. **Instrument the loop:** standard event schema and per-agent observation timeline.
2. **Connect reflection:** task completion triggers bounded reflection using task and
   reviewer evidence; persist as unverified candidate memory.
3. **Independent evaluation:** rubric registry, evaluator versioning, blind replay and
   verified-outcome scoring.
4. **Proposal queue:** create, review, reject and revise versioned improvement proposals.
5. **Sandbox tests:** offline replay, regression, security checks and rollback artifacts.
6. **Controlled promotion:** canary deployment of approved prompts/skills/config only.
7. **Permission enforcement:** dispatcher checks governance status and capability grants
   on every task; audit all allow/deny decisions.
8. **Fleet rollout:** pilot a small representative cohort, measure reliability, then
   expand in controlled waves.

## Non-negotiable operating boundary

Research-only. No broker execution, order routing, real-money actions or trading
automation. Learning and self-improvement apply to research quality, tool discipline,
evidence handling and workflow reliability only.
