/**
 * Regression tests: agent template registry wiring.
 *
 * The directory serves the backend's deterministic 550 template profiles
 * (backend preferred, faithful local port as fallback). Templates are
 * labelled templates with null performance — never independent agents.
 * Parity fixtures are the exact values backend workers.py generates.
 * Run with: npm test (Node >= 22.18 type-stripping).
 */
import test from "node:test";
import assert from "node:assert/strict";

delete process.env.MARKET_MIND_API_URL;
delete process.env.MARKET_MIND_API_TOKEN;

const { listTemplateWorkers, workerToAgentView, queryAgents, loadAgentViews, findAgentView, assertUniqueStableAgentIds } =
  await import("../src/lib/agentRegistry.ts");

test("local port matches backend workers.py generation exactly (spot parity)", () => {
  const workers = listTemplateWorkers();
  assert.equal(workers.length, 550);
  const w1 = workers[0];
  assert.equal(w1.id, "worker_001");
  assert.equal(w1.name, "Trend Analyst 001");
  assert.equal(w1.department, "technical_analysis");
  assert.equal(w1.specialty, "trend");
  assert.deepEqual(w1.skill_refs, ["trader-scanner", "mm-skill-001", "mm-skill-002"]);

  const w7 = workers[6];
  assert.equal(w7.id, "worker_007");
  assert.equal(w7.name, "Trend Analyst 007");
  assert.equal(w7.department, "equities_fundamentals");
  assert.deepEqual(w7.skill_refs, ["trader-analyst", "mm-skill-013", "mm-skill-014"]);

  const w550 = workers[549];
  assert.equal(w550.id, "worker_550");
  assert.equal(w550.name, "Economic Surprise Analyst 550");
  assert.equal(w550.department, "commodities");
  assert.equal(w550.specialty, "economic_surprise");
  assert.deepEqual(w550.skill_refs, ["trader-news", "mm-skill-199", "mm-skill-200"]);
});

test("template mapping never invents performance", () => {
  const views = listTemplateWorkers().map(workerToAgentView);
  assert.equal(views.length, 550);
  for (const view of views) {
    assert.equal(view.status, "template");
    assert.equal(view.accuracy, null);
    assert.equal(view.pnl, null);
    assert.equal(view.latencyMs, null);
    assert.equal(view.signalsCount, 0);
    assert.equal(view.model, "shared_central_intelligence");
  }
  assert.equal(views[0].codename, "Trend Analyst 001");
  assert.equal(views[0].callsign, "worker_001");
});

test("query filters and paginates without hiding templates", () => {
  const views = listTemplateWorkers().map(workerToAgentView);
  const page1 = queryAgents(views, { page: 1, perPage: 12 }, "template-registry");
  assert.equal(page1.total, 550);
  assert.equal(page1.items.length, 12);
  assert.equal(page1.totalPages, Math.ceil(550 / 12));

  const crypto = queryAgents(views, { focus: "crypto" }, "template-registry");
  assert.ok(crypto.total > 0);
  assert.ok(crypto.items.every((v) => v.focus === "crypto"));

  const search = queryAgents(views, { q: "worker_007" }, "template-registry");
  assert.equal(search.total, 1);
  assert.equal(search.items[0].callsign, "worker_007");

  const byStatus = queryAgents(views, { status: "template" }, "template-registry");
  assert.equal(byStatus.total, 550);
  const activeOnly = queryAgents(views, { status: "active" }, "template-registry");
  assert.equal(activeOnly.total, 0);
});

test("loadAgentViews prefers backend registry, falls back to local port", async () => {
  const backendFetch = async () => Response.json({
    count: 1,
    workers: [{
      id: "worker_042", name: "Backend Analyst 042", department: "crypto_markets",
      specialty: "momentum", model: "shared_central_intelligence", status: "template",
    }],
  });
  const fromBackend = await loadAgentViews({ MARKET_MIND_API_URL: "https://backend.test" }, backendFetch);
  assert.equal(fromBackend.dataOrigin, "backend-template-registry");
  assert.equal(fromBackend.views.length, 1);
  assert.equal(fromBackend.views[0].focus, "crypto");

  const failingFetch = async () => { throw new Error("down"); };
  const fromLocal = await loadAgentViews({ MARKET_MIND_API_URL: "https://backend.test" }, failingFetch);
  assert.equal(fromLocal.dataOrigin, "template-registry");
  assert.equal(fromLocal.views.length, 550);
});

test("findAgentView resolves numeric id and callsign, misses cleanly", () => {
  const views = listTemplateWorkers().map(workerToAgentView);
  assert.equal(findAgentView(views, "1")?.callsign, "worker_001");
  assert.equal(findAgentView(views, "worker_550")?.id, 550);
  assert.equal(findAgentView(views, "9999"), null);
  assert.equal(findAgentView(views, "nope"), null);
});

test("/api/agents route serves templates with honest null performance", async () => {
  const { GET } = await import("../src/app/api/agents/route.ts");
  const response = await GET(new Request("http://terminal.test/api/agents?page=1&perPage=12"));
  assert.equal(response.status, 200);
  const payload = await response.json();
  assert.equal(payload.total, 550);
  assert.equal(payload.dataOrigin, "template-registry");
  assert.ok(payload.items.length > 0);
  assert.ok(payload.items.every((i) => i.status === "template" && i.accuracy === null && i.pnl === null));
});

test("/api/agents/[id] resolves callsign and 404s unknown ids", async () => {
  const { GET } = await import("../src/app/api/agents/[id]/route.ts");
  const found = await GET(new Request("http://terminal.test/api/agents/worker_007"), {
    params: Promise.resolve({ id: "worker_007" }),
  });
  assert.equal(found.status, 200);
  const body = await found.json();
  assert.equal(body.codename, "Trend Analyst 007");
  assert.equal(body.dataOrigin, "template-registry");

  const missing = await GET(new Request("http://terminal.test/api/agents/9999"), {
    params: Promise.resolve({ id: "9999" }),
  });
  assert.equal(missing.status, 404);
});

test("duplicate agent IDs are rejected and template roster separates identity from telemetry", () => {
  const views = listTemplateWorkers().map(workerToAgentView);
  assert.doesNotThrow(() => assertUniqueStableAgentIds(views));
  const withDup = [...views.slice(0, 5), { ...views[0] }];
  assert.throws(() => assertUniqueStableAgentIds(withDup), /Duplicate agent id/);
  assert.throws(() => queryAgents(withDup, {}, "template-registry"), /Duplicate agent id/);

  const page = queryAgents(views, { page: 1, perPage: 12 }, "template-registry");
  assert.equal(page.rosterKind, "template_identity_only");
  assert.equal(page.telemetryStatus, "UNAVAILABLE");
});
