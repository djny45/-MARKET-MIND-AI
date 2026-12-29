import test from "node:test";
import assert from "node:assert/strict";
import {
  fetchAgentProposals,
  fetchAgentSelfModel,
  fetchAgentTelemetry,
  reviewAgentProposal,
} from "../src/lib/agentTelemetry.ts";

test("fetchAgentSelfModel fails closed when backend unconfigured", async () => {
  const res = await fetchAgentSelfModel("worker_001", {});
  assert.equal(res.available, false);
  assert.equal(res.reason, "backend_unconfigured");
});

test("fetchAgentSelfModel parses persisted self-model fields", async () => {
  const mockFetch = async () =>
    new Response(
      JSON.stringify({
        agent_id: "worker_001",
        health: "healthy",
        task_stats: { total_tasks: 3, completed_tasks: 3, failed_tasks: 0, llm_results_count: 3, non_llm_results_count: 0 },
        audit_summary: { audit_pass_rate: 1.0, latest_audit_status: "passed" },
        track_record: { calibration_score: 0.75, department_calibration_score: 0.7, scored_claims: 2, pending_claims: 1, unscorable_claims: 0 },
        data_freshness: { latest_input_freshness: "2026-12-29 15:50 IST" },
        skills: { latest_skills_used: ["trader-scanner"] },
        governance: { pending_proposals_count: 1, approved_lessons_count: 0 },
        uncertainty_statement: "Persisted SQLite summary only.",
        missing_evidence: ["no_realized_market_outcomes_scored_yet"],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );

  const model = await fetchAgentSelfModel("worker_001", { MARKET_MIND_API_URL: "http://127.0.0.1:18080" }, mockFetch);
  assert.equal(model.available, true);
  assert.equal(model.health, "healthy");
  assert.equal(model.llmResultsCount, 3);
  assert.equal(model.calibrationScore, 0.75);
  assert.deepEqual(model.latestSkillsUsed, ["trader-scanner"]);
});

test("fetchAgentProposals and reviewAgentProposal round-trip with bearer header", async () => {
  let seenAuth = "";
  const mockFetch = async (url, init) => {
    seenAuth = init?.headers?.Authorization ?? "";
    if (String(url).includes("/review")) {
      return new Response(JSON.stringify({ status: "approved" }), { status: 200 });
    }
    return new Response(
      JSON.stringify({
        proposals: [
          {
            proposal_id: "11111111-2222-3333-4444-555555555555",
            worker_id: "worker_001",
            title: "Cite IST close time",
            lesson_summary: "Improved audit pass rate",
            proposed_adjustment: "Always cite IST close timestamp",
            status: "pending_review",
            created_at: "2026-12-29T12:00:00Z",
          },
        ],
      }),
      { status: 200 },
    );
  };

  const env = { MARKET_MIND_API_URL: "http://127.0.0.1:18080", MARKET_MIND_API_TOKEN: "tok123" };
  const listed = await fetchAgentProposals("worker_001", env, mockFetch);
  assert.equal(listed.available, true);
  assert.equal(listed.proposals.length, 1);
  assert.equal(seenAuth, "Bearer tok123");

  const rev = await reviewAgentProposal(
    "11111111-2222-3333-4444-555555555555",
    "approved",
    "yogesh",
    "ok",
    env,
    mockFetch,
  );
  assert.equal(rev.ok, true);
  assert.equal(rev.status, "approved");
});

test("fetchAgentTelemetry surfaces latest_audit_status and latest_skills_used", async () => {
  const mockFetch = async () =>
    new Response(
      JSON.stringify({
        roster_identity: { id: "worker_001" },
        operational_telemetry: {
          status: "AVAILABLE",
          task_count: 2,
          latest_task_id: "t1",
          latest_task_status: "completed",
          latest_result_status: "completed_with_llm",
          llm_result_available: true,
          latest_audit_status: "passed",
          latest_audit_failed_checks: [],
          latest_skills_used: ["trader-scanner", "trader-risk"],
        },
      }),
      { status: 200 },
    );

  const snap = await fetchAgentTelemetry({ MARKET_MIND_API_URL: "http://127.0.0.1:18080" }, mockFetch, { workerId: "worker_001" });
  assert.equal(snap.agents[0].latestAuditStatus, "passed");
  assert.deepEqual(snap.agents[0].latestSkillsUsed, ["trader-scanner", "trader-risk"]);
});
