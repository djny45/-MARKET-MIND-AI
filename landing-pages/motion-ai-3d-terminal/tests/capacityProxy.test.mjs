import test from "node:test";
import assert from "node:assert/strict";

const route = await import("../src/app/api/research/capacity/[...path]/route.ts");

test("capacity proxy rejects unsupported endpoints and invalid JSON", async () => {
  const bad = await route.POST(
    new Request("http://terminal.test/api/research/capacity/evil", { method: "POST", body: "{}" }),
    { params: Promise.resolve({ path: ["evil"] }) },
  );
  assert.equal(bad.status, 400);
  const malformed = new Request("http://terminal.test/api/research/capacity/calibrate", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: "{bad",
  });
  assert.equal((await route.POST(malformed, { params: Promise.resolve({ path: ["calibrate"] }) })).status, 400);
});

test("capacity proxy forwards with server-side token only", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  const savedToken = process.env.MARKET_MIND_API_TOKEN;
  process.env.MARKET_MIND_API_URL = "https://backend.test";
  process.env.MARKET_MIND_API_TOKEN = "server-only-secret";
  const original = globalThis.fetch;
  let seen = null;
  globalThis.fetch = async (url, init) => {
    seen = { url: String(url), headers: new Headers(init.headers) };
    return Response.json({ instruments_calibrated: 1 });
  };
  try {
    const req = new Request("http://terminal.test/api/research/capacity/calibrate", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: '{"max_symbols":5}',
    });
    req.headers.set("Authorization", "Bearer caller-token");
    const res = await route.POST(req, { params: Promise.resolve({ path: ["calibrate"] }) });
    assert.equal(res.status, 200);
    assert.equal(seen.url, "https://backend.test/api/research/capacity/calibrate");
    assert.equal(seen.headers.get("authorization"), "Bearer server-only-secret");
  } finally {
    globalThis.fetch = original;
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
    if (savedToken === undefined) delete process.env.MARKET_MIND_API_TOKEN; else process.env.MARKET_MIND_API_TOKEN = savedToken;
  }
});
