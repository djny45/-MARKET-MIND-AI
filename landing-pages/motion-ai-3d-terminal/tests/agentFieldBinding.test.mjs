import test from "node:test";
import assert from "node:assert/strict";
import { FIELD_AGENT_COUNT, bind550AgentField, normalizeFieldState } from "../src/lib/agentFieldBinding.ts";

function make550Records() {
  return Array.from({ length: FIELD_AGENT_COUNT }, (_, i) => ({
    agent_id: `worker_${String(i + 1).padStart(3, "0")}`,
    name: `Analyst ${i + 1}`,
    role: "Quantitative Research",
    department: i % 2 === 0 ? "Technical Analysis" : "Macro",
    state: i === 0 ? "researching" : i === 1 ? "awaiting_approval" : i < 10 ? "idle" : "failed_offline",
    task_count: i < 10 ? 2 : 0,
    last_heartbeat: i < 10 ? "2026-12-29T18:00:00Z" : null,
    is_stale: i === 2,
  }));
}

test("bind550AgentField maps 550 stable IDs 1:1 with deterministic coordinates and aggregate overlay", () => {
  const recs = make550Records();
  const a = bind550AgentField(recs);
  const b = bind550AgentField([...recs].reverse());
  assert.equal(a.points.length, 550);
  assert.equal(a.overlay.reconciled, true);
  assert.equal(a.overlay.activeCount, 10);
  assert.equal(a.overlay.failedCount, 540);
  assert.equal(a.overlay.staleCount, 1);
  assert.equal(a.overlay.provenance, "stale");
  assert.equal(a.overlay.taskThroughputTotal, 20);
  assert.deepEqual(
    a.points.map((p) => [p.agentId, p.x, p.y, p.z]),
    b.points.map((p) => [p.agentId, p.x, p.y, p.z]),
  );
});

test("bind550AgentField detects duplicate and missing IDs and fails closed when all offline", () => {
  const partial = make550Records().slice(0, 549);
  partial.push(partial[0]);
  const res = bind550AgentField(partial);
  assert.equal(res.overlay.reconciled, false);
  assert.deepEqual(res.overlay.duplicateIds, ["worker_001"]);
  assert.deepEqual(res.overlay.missingIds, ["worker_550"]);
  assert.equal(normalizeFieldState("unknown_state"), "failed_offline");
});
