import test from "node:test";
import assert from "node:assert/strict";

const route = await import("../src/app/api/research/scenarios/[...path]/route.ts");

test("scenario proxy rejects unsupported paths", async () => {
  const res = await route.POST(
    new Request("http://terminal.test/api/research/scenarios/evil", { method: "POST", body: "{}" }),
    { params: Promise.resolve({ path: ["evil"] }) },
  );
  assert.equal(res.status, 400);
});

test("scenario proxy allows validate endpoint with server-side token", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  const savedToken = process.env.MARKET_MIND_API_TOKEN;
  process.env.MARKET_MIND_API_URL = "https://backend.test";
  process.env.MARKET_MIND_API_TOKEN = "server-only-secret";
  const original = globalThis.fetch;
  let seen = null;
  globalThis.fetch = async (url, init) => {
    seen = { url: String(url), headers: new Headers(init.headers) };
    return Response.json({ instruments_validated: 2 });
  };
  try {
    const res = await route.POST(
      new Request("http://terminal.test/api/research/scenarios/validate", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: '{"max_symbols":5}',
      }),
      { params: Promise.resolve({ path: ["validate"] }) },
    );
    assert.equal(res.status, 200);
    assert.equal(seen.url, "https://backend.test/api/research/scenarios/validate");
    assert.equal(seen.headers.get("authorization"), "Bearer server-only-secret");
  } finally {
    globalThis.fetch = original;
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
    if (savedToken === undefined) delete process.env.MARKET_MIND_API_TOKEN; else process.env.MARKET_MIND_API_TOKEN = savedToken;
  }
});

test("scenario proxy forwards only with server-side token", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  const savedToken = process.env.MARKET_MIND_API_TOKEN;
  process.env.MARKET_MIND_API_URL = "https://backend.test/";
  process.env.MARKET_MIND_API_TOKEN = "server-only-secret";
  const original = globalThis.fetch;
  let seen = null;
  globalThis.fetch = async (url, init) => {
    seen = { url: String(url), headers: new Headers(init.headers), body: init.body };
    return Response.json({ simulation_id: "mc-test" });
  };
  try {
    const req = new Request("http://terminal.test/api/research/scenarios/simulate", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: '{"instrument":"BTCUSD"}',
    });
    req.headers.set("Authorization", "Bearer caller-token");
    const res = await route.POST(req, { params: Promise.resolve({ path: ["simulate"] }) });
    assert.equal(res.status, 200);
    assert.equal(seen.url, "https://backend.test/api/research/scenarios/simulate");
    assert.equal(seen.headers.get("authorization"), "Bearer server-only-secret");
    assert.equal((await res.json()).simulation_id, "mc-test");
  } finally {
    globalThis.fetch = original;
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
    if (savedToken === undefined) delete process.env.MARKET_MIND_API_TOKEN; else process.env.MARKET_MIND_API_TOKEN = savedToken;
  }
});

test("scenario proxy rejects oversized upstream responses", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  process.env.MARKET_MIND_API_URL = "https://backend.test";
  const original = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ instruments: "x".repeat(5_100_000) });
  try {
    const res = await route.POST(
      new Request("http://terminal.test/api/research/scenarios/validate", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
      }),
      { params: Promise.resolve({ path: ["validate"] }) },
    );
    assert.equal(res.status, 502);
    assert.equal((await res.json()).detail, "Scenario response too large");
  } finally {
    globalThis.fetch = original;
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
  }
});
