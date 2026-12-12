import test from "node:test";
import assert from "node:assert/strict";

process.env.MARKET_MIND_API_URL = "https://backend.test";
process.env.MARKET_MIND_API_TOKEN = "backend-secret";
process.env.MARKET_MIND_API_TIMEOUT_MS = "2000";

const fiveMarket = await import("../src/app/api/five-market/route.ts");
const skillList = await import("../src/app/api/skills/route.ts");
const skillDetail = await import("../src/app/api/skills/[skillId]/route.ts");
const backendStatus = await import("../src/app/api/backend/route.ts?read-proxy-test");

function installFetch(payloadFor) {
  const calls = [];
  const original = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    const href = String(url);
    calls.push({ url: href, init });
    return Response.json(payloadFor(href));
  };
  return { calls, restore: () => { globalThis.fetch = original; } };
}

function assertNoToken(text) {
  assert.ok(!text.includes("backend-secret"), "response must not disclose backend token");
}

test("read-only proxy routes expose GET only", () => {
  for (const route of [fiveMarket, skillList, skillDetail, backendStatus]) {
    assert.equal(typeof route.GET, "function");
    for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
      assert.equal(route[method], undefined, `${method} must not be exported`);
    }
  }
});

test("five-market proxy uses the server token upstream without returning it", async () => {
  const mock = installFetch(() => ({
    markets: [{
      market_group: "us",
      market_status: "fresh",
      headline: "HISTORICAL",
      quotes: [{
        status: "HISTORICAL",
        source: "yahoo-us-equities",
        timestamp: "2026-12-07T00:00:00Z",
        retrieved_at: "2026-12-07T00:05:00Z",
        last: 100,
      }],
    }],
    totals: { markets: 1, quotes: 1, usable: 1, unavailable: 0, stale: 0 },
  }));
  try {
    const response = await fiveMarket.GET();
    assert.equal(response.status, 200);
    assert.equal(mock.calls.length, 1);
    assert.equal(mock.calls[0].init.headers.Authorization, "Bearer backend-secret");
    assert.equal(mock.calls[0].url, "https://backend.test/api/terminal/five-market");
    assertNoToken(await response.text());
  } finally {
    mock.restore();
  }
});

test("skill list and detail proxies keep fixed upstream paths and hide the token", async () => {
  const mock = installFetch((url) => (
    url.endsWith("/api/skills")
      ? { skills: [{ id: "trader-risk" }] }
      : { id: "trader-risk", content: "research only" }
  ));
  try {
    const list = await skillList.GET();
    assert.equal(list.status, 200);
    assertNoToken(await list.text());

    const detail = await skillDetail.GET(new Request("http://terminal.test"), {
      params: Promise.resolve({ skillId: "trader-risk" }),
    });
    assert.equal(detail.status, 200);
    assertNoToken(await detail.text());
    assert.deepEqual(mock.calls.map((call) => call.url), [
      "https://backend.test/api/skills",
      "https://backend.test/api/skills/trader-risk",
    ]);
    for (const call of mock.calls) {
      assert.equal(call.init.headers.Authorization, "Bearer backend-secret");
    }
  } finally {
    mock.restore();
  }
});

test("backend status probe returns masked integration state without the token", async () => {
  const mock = installFetch((url) => {
    if (url.endsWith("/api/health")) return { status: "ok" };
    if (url.endsWith("/api/workers")) return { count: 3 };
    if (url.endsWith("/api/providers/status")) return { available_adapters: [] };
    if (url.endsWith("/api/integrations/status")) {
      return { integrations: [{ name: "exocharts", label: "Exocharts", status: "configured", credential_configured: true, connection_verified: false, env_vars: [], purpose: "", boundary: "" }] };
    }
    return {};
  });
  try {
    const response = await backendStatus.GET(new Request("http://terminal.test/api/backend"));
    assert.equal(response.status, 200);
    const body = await response.json();
    assert.equal(body.status, "connected");
    assert.equal(body.integrations[0].name, "exocharts");
    assertNoToken(JSON.stringify(body));
    for (const call of mock.calls) {
      assert.equal(call.init.headers.Authorization, "Bearer backend-secret");
    }
  } finally {
    mock.restore();
  }
});
