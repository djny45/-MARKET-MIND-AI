import test from "node:test";
import assert from "node:assert/strict";
import {
  EXPECTED_AGENT_COUNT,
  build3DNetworkLayout,
  filterNetworkNodes,
  parseAgentMapPayload,
  pickNodeAtPoint,
  projectNodes3D,
  validateAgentRoster,
} from "../src/lib/agentNetwork3d.ts";

function make550Nodes() {
  const depts = ["Technical Analysis", "Macro", "Risk", "Volatility", "Commodities"];
  return Array.from({ length: EXPECTED_AGENT_COUNT }, (_, i) => ({
    id: `worker_${String(i + 1).padStart(3, "0")}`,
    numericId: i + 1,
    name: `Analyst ${i + 1}`,
    department: depts[i % depts.length],
    focus: depts[i % depts.length],
    specialty: "Quantitative research",
    status: i < 10 ? "completed_with_llm" : "unavailable",
    taskCount: i < 10 ? 2 : 0,
    lastHeartbeatAt: i < 10 ? "2026-12-29T18:00:00Z" : null,
    skills: [],
  }));
}

test("validateAgentRoster enforces 550 unique stable IDs and flags duplicates/missing", () => {
  const full = make550Nodes();
  assert.equal(validateAgentRoster(full).valid, true);

  const dup = [...full.slice(0, 549), full[0]];
  const dupRes = validateAgentRoster(dup);
  assert.equal(dupRes.valid, false);
  assert.deepEqual(dupRes.duplicateIds, ["worker_001"]);
  assert.deepEqual(dupRes.missingIds, ["worker_550"]);
});

test("build3DNetworkLayout maps each stable ID deterministically to 3D coords and never invents edges", () => {
  const nodes = make550Nodes();
  const l1 = build3DNetworkLayout(nodes);
  const l2 = build3DNetworkLayout([...nodes].reverse());
  assert.equal(l1.nodes.length, 550);
  assert.equal(l1.edges.length, 0);
  assert.deepEqual(
    l1.nodes.map((n) => [n.id, n.x, n.y, n.z]),
    l2.nodes.map((n) => [n.id, n.x, n.y, n.z]),
  );
  // Genuine 3D spread (non-zero Z variance, not a 2D flat grid)
  const zVals = l1.nodes.map((n) => n.z);
  assert.ok(Math.max(...zVals) - Math.min(...zVals) > 1.0);
});

test("filterNetworkNodes, projectNodes3D, and pickNodeAtPoint select individual nodes", () => {
  const { nodes } = build3DNetworkLayout(make550Nodes());
  const macro = filterNetworkNodes(nodes, { focus: "Macro" });
  assert.equal(macro.length, 110);
  const single = filterNetworkNodes(nodes, { query: "worker_042" });
  assert.equal(single.length, 1);
  assert.equal(single[0].id, "worker_042");

  const projected = projectNodes3D(single, { yaw: 0.3, pitch: 0.2, zoom: 1.0 }, { width: 400, height: 240 });
  const hit = pickNodeAtPoint(projected, projected[0].sx, projected[0].sy);
  assert.equal(hit?.id, "worker_042");
});

test("parseAgentMapPayload fails closed to unavailable on API failure or incomplete payload", () => {
  const bad = parseAgentMapPayload(null);
  assert.equal(bad.provenance, "unavailable");
  assert.equal(bad.completeRoster, false);
  assert.equal(bad.researchOnly, true);
  assert.equal(bad.brokerExecution, false);
});
