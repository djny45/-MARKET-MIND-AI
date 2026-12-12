/**
 * Regression tests: token-bearing market-structure proxy must fail closed.
 *
 * When MARKET_MIND_API_TOKEN is configured, the proxy spends it on the
 * caller's behalf. Without a matching operator token the request must be
 * rejected before any upstream call; the backend token must never be
 * forwarded on anonymous authority.
 * Run with: npm test (Node >= 22.18 type-stripping).
 */
import test from "node:test";
import assert from "node:assert/strict";

const { handleMarketStructureRequest } = await import("../src/lib/marketStructureProxy.ts");

const VALID_BODY = {
  high: [1, 2, 3],
  low: [1, 2, 3],
  close: [1, 2, 3],
  swing_length: 3,
};

function request(body = VALID_BODY, operatorToken = null) {
  const headers = { "content-type": "application/json" };
  if (operatorToken !== null) headers["x-terminal-operator-token"] = operatorToken;
  return new Request("http://localhost/api/research/market-structure", {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  });
}

function stubFetch(response) {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url, init });
    return response;
  };
  return { calls, fetchImpl };
}

const OK_UPSTREAM = () =>
  new Response(JSON.stringify({ swings: [] }), {
    status: 200,
    headers: { "content-type": "application/json" },
  });

test("unconfigured backend URL returns 503 without an upstream call", async () => {
  const { calls, fetchImpl } = stubFetch(OK_UPSTREAM());
  const res = await handleMarketStructureRequest(request(), {}, fetchImpl);
  assert.equal(res.status, 503);
  assert.equal(calls.length, 0);
});

test("backend token present + no operator header -> 403, no upstream call", async () => {
  const { calls, fetchImpl } = stubFetch(OK_UPSTREAM());
  const env = {
    MARKET_MIND_API_URL: "http://backend",
    MARKET_MIND_API_TOKEN: "backend-secret",
    TERMINAL_REFRESH_OPERATOR_TOKEN: "operator-secret",
  };
  const res = await handleMarketStructureRequest(request(), env, fetchImpl);
  assert.equal(res.status, 403);
  assert.equal(calls.length, 0);
});

test("backend token present + wrong operator token -> 403, no upstream call", async () => {
  const { calls, fetchImpl } = stubFetch(OK_UPSTREAM());
  const env = {
    MARKET_MIND_API_URL: "http://backend",
    MARKET_MIND_API_TOKEN: "backend-secret",
    TERMINAL_REFRESH_OPERATOR_TOKEN: "operator-secret",
  };
  const res = await handleMarketStructureRequest(request(VALID_BODY, "wrong"), env, fetchImpl);
  assert.equal(res.status, 403);
  assert.equal(calls.length, 0);
});

test("backend API token does not double as the operator token", async () => {
  const { calls, fetchImpl } = stubFetch(OK_UPSTREAM());
  const env = {
    MARKET_MIND_API_URL: "http://backend",
    MARKET_MIND_API_TOKEN: "backend-secret",
  };
  const res = await handleMarketStructureRequest(
    request(VALID_BODY, "backend-secret"),
    env,
    fetchImpl,
  );
  assert.equal(res.status, 403);
  assert.equal(calls.length, 0);
});

test("matching operator token forwards with the backend bearer attached", async () => {
  const { calls, fetchImpl } = stubFetch(OK_UPSTREAM());
  const env = {
    MARKET_MIND_API_URL: "http://backend/",
    MARKET_MIND_API_TOKEN: "backend-secret",
    TERMINAL_REFRESH_OPERATOR_TOKEN: "operator-secret",
  };
  const res = await handleMarketStructureRequest(
    request(VALID_BODY, "operator-secret"),
    env,
    fetchImpl,
  );
  assert.equal(res.status, 200);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].init.headers.Authorization, "Bearer backend-secret");
});

test("no backend token configured -> request proceeds without Authorization", async () => {
  const { calls, fetchImpl } = stubFetch(OK_UPSTREAM());
  const res = await handleMarketStructureRequest(
    request(),
    { MARKET_MIND_API_URL: "http://backend" },
    fetchImpl,
  );
  assert.equal(res.status, 200);
  assert.equal(calls[0].init.headers.Authorization, undefined);
});

test("malformed series is rejected with 400 before any upstream call", async () => {
  const { calls, fetchImpl } = stubFetch(OK_UPSTREAM());
  const bad = { high: [1, 2], low: [1, 2, 3], close: [1, 2, 3] };
  const res = await handleMarketStructureRequest(
    request(bad),
    { MARKET_MIND_API_URL: "http://backend" },
    fetchImpl,
  );
  assert.equal(res.status, 400);
  assert.equal(calls.length, 0);
});
