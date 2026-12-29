# MARKET-MIND-AI Agent Governance Office

## Purpose

Operate the 550 specialist agents as a governed research organization. The
organization is supervised centrally, managed by departments, and executed by
specialist agents. This is a governance design, not a claim that all roles are
already implemented or active.

## Organization chart

1. **Chief Intelligence Supervisor (CIS / Office of the Boss)**
   - Owns global task policy, agent admission, performance oversight, incident
     review, permission tiers, and audit reporting.
   - Assigns work through the orchestrator; does not fabricate research results.
   - Can pause dispatch, restrict an agent, or request a human review.
2. **Department Managers**
   - One manager per department.
   - Allocate tasks, review workload, compare peer performance within the
     same specialty, and escalate quality or reliability concerns to the CIS.
3. **Specialist Agents (550 profiles)**
   - Each has a stable identity, specialty, scoped memory, allowed skills,
     task history, and measurable outputs.
   - Agents may collaborate through recorded task/evidence handoffs.
4. **Independent Quality & Audit Office**
   - Evaluates evidence traceability, factual/source support, task completion,
     calibration, reproducibility, and collaboration.
   - Must be logically separate from the agent being evaluated.
5. **Human Governance / Owner**
   - Approves policy changes, high-impact suspensions, permission expansions,
     and any future external side effects.

## Agent lifecycle and permission tiers

- **ACTIVE**: eligible for normal, policy-allowed research tasks.
- **WATCH**: quality or reliability concern; increased sampling and review.
- **PROBATION**: restricted task scope; required coaching/re-evaluation plan.
- **RESTRICTED**: read-only research or low-risk tasks only; no delegation or
  privileged tools unless explicitly allowed by policy.
- **SUSPENDED**: no new task dispatch; preserve history and evidence for review.
- **RECOVERY**: controlled re-entry after passing independent re-evaluation.

A single poor result must not automatically suspend an agent. State transitions
must consider minimum sample counts, confidence, severity, repeated failures,
task difficulty, data/provider quality, and specialty-specific baselines.
Every restriction must have a reason, evidence references, policy version,
actor, timestamp, review date, and appeal/review path.

## Performance scorecard

Do not collapse performance into a single opaque score. Keep a vector of
separately inspectable measures:

- Research quality: claim/source traceability and independent factual review.
- Task reliability: completion rate, timeout rate, retry rate, and failure causes.
- Skill execution: selected skill, loaded instruction version, handler result,
  and output provenance.
- Evidence quality: source freshness, provenance, coverage, and uncertainty.
- Forecast evaluation: only when a forecast can be scored against later
  verified observations, with horizon and benchmark recorded.
- Collaboration: useful, non-duplicative contributions and successful handoffs.
- Resource efficiency: inference/latency/cost where measured.

The existing deterministic research traceability evaluator is only a structural
check. It is not a measure of factual correctness or predictive performance.
Never label its output as a complete agent-performance score.

## Supervisor review loop

1. Collect immutable task, inference, skill, evidence, and evaluation events.
2. Normalize results by task type, specialty, horizon, and data quality.
3. Require a minimum evidence window before non-emergency restriction.
4. Compare with specialty peers and the agent's own baseline.
5. Have the independent audit layer review flagged agents.
6. Apply the least restrictive suitable state transition.
7. Notify the department manager and record the reason.
8. Re-evaluate after the review interval; restore permissions only after a
   documented pass.

## Minimum event contract

Each task record should link:

- task_id, agent_id, department, task_type, and policy_version
- assigned skill IDs and exact skill versions
- skill selection and loading events
- model/provider identifier, inference status, and timing
- evidence/source references and provenance
- output artifact hash and validation results
- retries, handoffs, reviewer identity, and final disposition

Execution is proven only when the event chain shows the skill instructions
reached the model/handler and the resulting output is linked to that task.
Assignment or file loading alone is not execution.

## Guardrails

- Research-only by default; no broker, order, or fund movement permissions.
- Least privilege: permissions are granted per task and tool, not globally.
- The CIS cannot silently rewrite agent memories, scores, or audit history.
- Agents cannot approve their own permission elevation or appeal.
- Human approval is required for permanent suspension, policy changes, or
  external side effects.
- Keep raw evidence and immutable audit events for reproducibility.
- Provide a manual override and a documented recovery route.

## Implementation sequence

1. Add event schema and append-only audit log.
2. Add agent status and permission policy model.
3. Build CIS dashboard/API for fleet health, queue, exceptions, and scorecards.
4. Add department-manager views and escalation workflow.
5. Connect skill execution and model inference events to task IDs.
6. Add independent evaluator and sample-size-aware policy engine.
7. Run a BTCUSD research pilot with a small representative cohort.
8. Expand in controlled waves; do not activate all 550 simultaneously until
   reliability, load, and safety tests pass.

## Acceptance criteria

- Every dispatched task has an owner, policy, event trail, and final state.
- The CIS can see all 550 profiles and distinguish registered, eligible,
  running, idle, failed, restricted, and suspended agents.
- Every performance flag links to evidence and a reproducible evaluation.
- No agent is restricted solely because it has too few observations.
- Restrictions are enforced by the dispatch/tool permission layer, not just
  displayed in the UI.
- An agent can recover through a documented, independently evaluated process.
- Broker execution remains disabled.
