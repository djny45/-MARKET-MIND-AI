import test from "node:test";
import assert from "node:assert/strict";

const { handleMarketStructureRequest } = await import("../src/lib/marketStructureProxy.ts");

const ENV = {
  MARKET_MIND_API_URL: "https://backend.test",
  MARKET_MIND_API_TOKEN: "backend-secret",
  TERMINAL_REFRESH_OPERATOR_TOKEN: "operator-secret",
};

function request(body, token) {
  const headers = { "content-type": "application/json" };
  if (token !== undefined) headers["x-terminal-operator-token"] = token;
  return new Request("http://terminal.test/api/research/market-structure", {
    method: "POST",
    headers,
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

const validBody = {
  high: [11, 12, 13],
  low: [9, 10, 11],
  close: [10, 11, 12],
  swing_length: 3,
};

function recordingFetch(payload = { ok: true }) {
  const calls = [];
  const impl = async (url, init) => {
    calls.push({ url: String(url), init });
    return Response.json(payload);
  };
  return { calls, impl };
}

test("token-bearing market-structure proxy rejects missing/wrong operator credentials", async () => {
  const { calls, impl } = recordingFetch();
  for (const token of [undefined, "", "wrong"]) {
    const response = await handleMarketStructureRequest(request(validBody, token), ENV, impl);
    assert.equal(response.status, 403);
    const text = await response.text();
    assert.ok(!text.includes("backend-secret"));
    assert.ok(!text.includes("operator-secret"));
  }
  assert.equal(calls.length, 0, "unauthorized requests never reach the backend");
});

test("authorized malformed requests fail before the upstream call", async () => {
  const { calls, impl } = recordingFetch();
  const malformed = await handleMarketStructureRequest(
    request("{not-json", "operator-secret"), ENV, impl,
  );
  assert.equal(malformed.status, 400);
  const invalid = await handleMarketStructureRequest(
    request({ high: [1, 2], low: [1, 2], close: [1, 2] }, "operator-secret"), ENV, impl,
  );
  assert.equal(invalid.status, 400);
  assert.equal(calls.length, 0);
});

test("authorized valid request uses backend token server-side without disclosing it", async () => {
  const { calls, impl } = recordingFetch({ latest_confirmed_trend: "up" });
  const response = await handleMarketStructureRequest(
    request(validBody, "operator-secret"), ENV, impl,
  );
  assert.equal(response.status, 200);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "https://backend.test/api/research/market-structure");
  assert.equal(calls[0].init.headers.Authorization, "Bearer backend-secret");
  const text = await response.text();
  assert.ok(!text.includes("backend-secret"));
  assert.ok(!text.includes("operator-secret"));
});

test("without a backend token the calculation stays public and sends no Authorization", async () => {
  const { calls, impl } = recordingFetch({ ok: true });
  const env = {
    MARKET_MIND_API_URL: "https://backend.test",
    TERMINAL_REFRESH_OPERATOR_TOKEN: "operator-secret",
  };
  const response = await handleMarketStructureRequest(request(validBody), env, impl);
  assert.equal(response.status, 200);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].init.headers.Authorization, undefined);
});
