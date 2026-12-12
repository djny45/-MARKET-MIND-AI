/**
 * Regression tests: local market-structure fallback.
 *
 * The TS port must match backend/app/market_structure.py on its own
 * fixtures, and the proxy must recompute locally when the upstream
 * answers 405 (legacy Worker) instead of surfacing "Method not allowed".
 * The operator gate still applies whenever a backend token is configured.
 * Run with: npm test (Node >= 22.18 type-stripping).
 */
import test from "node:test";
import assert from "node:assert/strict";

const { analyzeMarketStructure } = await import("../src/lib/marketStructure.ts");
const { handleMarketStructureRequest } = await import("../src/lib/marketStructureProxy.ts");

test("FVG detected only after third bar closes (backend fixture)", () => {
  const result = analyzeMarketStructure([10, 11, 13], [9, 10, 12], [9.5, 10.5, 12.5], 1);
  assert.equal(result.fair_value_gaps.length, 1);
  assert.equal(result.fair_value_gaps[0].direction, "bullish");
  assert.equal(result.fair_value_gaps[0].created_at, 2);
  assert.equal(result.fair_value_gaps[0].top, 12);
  assert.equal(result.fair_value_gaps[0].bottom, 10);
});

test("confirmed swing not exposed before right window (backend fixture)", () => {
  const result = analyzeMarketStructure(
    [9, 10, 15, 11, 10, 12, 9], [8, 9, 10, 9, 8, 9, 7], [8.5, 9.5, 12, 10, 9, 10, 8], 2,
  );
  const highs = result.swings.filter((s) => s.kind === "swing_high");
  assert.equal(highs.length, 1);
  assert.equal(highs[0].index, 2);
  assert.equal(highs[0].confirmed_at, 4);
});

test("bullish structure break uses only confirmed level (backend fixture)", () => {
  const result = analyzeMarketStructure(
    [9, 10, 15, 11, 10, 16], [8, 9, 10, 9, 8, 12], [8.5, 9.5, 12, 10, 9, 15.5], 2,
  );
  assert.ok(result.events.some((e) => e.direction === "bullish" && e.bar_index === 5));
  assert.equal(result.research_only, true);
  assert.equal(result.broker_execution, false);
});

test("invalid OHLC envelope is rejected", () => {
  assert.throws(
    () => analyzeMarketStructure([10, 11, 12], [9, 10, 11], [9.5, 12, 11.5], 1),
    /envelope/,
  );
});

function request(body, token) {
  const headers = { "content-type": "application/json" };
  if (token !== undefined) headers["x-terminal-operator-token"] = token;
  return new Request("http://terminal.test/api/research/market-structure", {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  });
}

const BODY = {
  high: [9, 10, 15, 11, 10, 12, 9],
  low: [8, 9, 10, 9, 8, 9, 7],
  close: [8.5, 9.5, 12, 10, 9, 10, 8],
  swing_length: 2,
};

test("upstream 405 falls back to local deterministic calculation", async () => {
  const env = { MARKET_MIND_API_URL: "https://backend.test" };
  const response = await handleMarketStructureRequest(
    request(BODY), env,
    async () => new Response(JSON.stringify({ detail: "Method Not Allowed" }), { status: 405 }),
  );
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("X-Market-Structure-Source"), "local-deterministic");
  const payload = await response.json();
  assert.equal(payload.method, "market_structure_confirmed_pivots_v1");
  assert.ok(payload.swings.some((s) => s.kind === "swing_high" && s.index === 2));
});

test("unconfigured backend computes locally without operator token", async () => {
  const env = {};
  const response = await handleMarketStructureRequest(request(BODY), env, async () => {
    throw new Error("must not be called");
  });
  assert.equal(response.status, 200);
  const payload = await response.json();
  assert.equal(payload.research_only, true);
});

test("operator gate still applies before local fallback when backend token configured", async () => {
  const env = {
    MARKET_MIND_API_URL: "https://backend.test",
    MARKET_MIND_API_TOKEN: "backend-secret",
    TERMINAL_REFRESH_OPERATOR_TOKEN: "operator-secret",
  };
  let calls = 0;
  const response = await handleMarketStructureRequest(request(BODY), env, async () => {
    calls += 1;
    return new Response("Method Not Allowed", { status: 405 });
  });
  assert.equal(response.status, 403);
  assert.equal(calls, 0);
  const text = await response.text();
  assert.ok(!text.includes("backend-secret"));
});
