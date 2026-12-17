/**
 * Regression tests: typed skill-catalog client. Normalization must accept
 * the shapes /api/skills actually returns (backend list or Worker pack
 * fallback), never invent upstream links, and fail closed to an honest
 * unavailable state.
 */
import test from "node:test";
import assert from "node:assert/strict";

const { fetchSkillsCatalog, unavailableCatalog, findSkill } = await import("../src/lib/skillsCatalog.ts");

function fakeFetch(payload, status = 200) {
  return async () => new Response(JSON.stringify(payload), { status, headers: { "content-type": "application/json" } });
}

test("normalizes the backend catalog shape, keeping only catalog-provided upstream links", async () => {
  const payload = {
    status: "available",
    count: 3,
    source: "backend",
    skills: [
      {
        id: "qlib-research",
        description: "Qlib-inspired experiment design.",
        mode: "research_evaluation_only",
        available: true,
        requires_external_tools: false,
        upstream: "https://github.com/microsoft/qlib",
      },
      { id: "freqtrade-backtest-research", description: "Backtest discipline.", mode: "research_and_paper_only", available: false },
      { id: "mm-skill-001", name: "Provider Adapter Design", description: "pack skill", mode: "research_evaluation_only", available: 1 },
    ],
  };
  const catalog = await fetchSkillsCatalog(fakeFetch(payload));
  assert.equal(catalog.available, true);
  assert.equal(catalog.count, 3);
  assert.equal(catalog.skills.length, 3);
  assert.equal(catalog.source, "backend");
  assert.equal(catalog.skills[0].upstream, "https://github.com/microsoft/qlib");
  assert.equal(catalog.skills[1].upstream, null);
  assert.equal(catalog.skills[1].available, false);
  assert.equal(catalog.skills[2].available, true);
  assert.equal(catalog.skills[2].name, "Provider Adapter Design");
  assert.equal(findSkill(catalog, "qlib-research").id, "qlib-research");
  assert.equal(findSkill(catalog, "missing"), null);
});

test("rejects invented upstream links (only https catalog fields survive)", async () => {
  const payload = {
    count: 1,
    skills: [
      { id: "evil", upstream: "javascript:alert(1)", description: "x", mode: "m", available: true },
      { id: "noscheme", upstream: "github.com/foo/bar", description: "x", mode: "m", available: true },
      { id: "ok", upstream: "https://github.com/microsoft/qlib", description: "x", mode: "m", available: true },
    ],
  };
  const catalog = await fetchSkillsCatalog(fakeFetch(payload));
  assert.equal(catalog.skills.find((s) => s.id === "evil").upstream, null);
  assert.equal(catalog.skills.find((s) => s.id === "noscheme").upstream, null);
  assert.equal(catalog.skills.find((s) => s.id === "ok").upstream, "https://github.com/microsoft/qlib");
});

test("HTTP failure, malformed body and empty lists fail closed to an honest unavailable state", async () => {
  const failed = await fetchSkillsCatalog(fakeFetch({ detail: "Skill API is unreachable", count: 0, skills: [] }, 503));
  assert.equal(failed.available, false);
  assert.equal(failed.count, 0);
  assert.equal(failed.skills.length, 0);
  assert.match(failed.detail, /unreachable/i);

  const empty = await fetchSkillsCatalog(fakeFetch({ status: "unavailable", count: 0, skills: [] }));
  assert.equal(empty.available, false);

  const throwing = await fetchSkillsCatalog(async () => {
    throw new Error("network down");
  });
  assert.equal(throwing.available, false);
  assert.match(throwing.detail, /request failed/i);

  const fallback = unavailableCatalog("explicit detail");
  assert.equal(fallback.source, "unavailable");
  assert.equal(fallback.count, 0);
});
