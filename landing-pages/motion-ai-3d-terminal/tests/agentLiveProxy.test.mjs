import test from "node:test";
import assert from "node:assert/strict";

const route = await import("../src/app/api/agent-live/[...path]/route.ts");

function req(method, path, body) {
  return new Request(`http://terminal.test/api/agent-live/${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
}

test("agent-live proxy rejects unsupported paths and invalid JSON", async () => {
  const bad = await route.GET(req("GET", "evil"), { params: Promise.resolve({ path: ["evil"] }) });
  assert.equal(bad.status, 400);
  const malformed = new Request("http://terminal.test/api/agent-live/tasks", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: "{bad",
  });
  const badPost = await route.POST(malformed, { params: Promise.resolve({ path: ["tasks"] }) });
  assert.equal(badPost.status, 400);
});

test("agent-live proxy forwards telemetry with server-side token only", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  const savedToken = process.env.MARKET_MIND_API_TOKEN;
  process.env.MARKET_MIND_API_URL = "https://backend.test";
  process.env.MARKET_MIND_API_TOKEN = "server-only-secret";
  const original = globalThis.fetch;
  let seen = null;
  globalThis.fetch = async (url, init) => {
    seen = { url: String(url), headers: new Headers(init.headers) };
    return Response.json({ registered_agent_profiles: 550, status_counts: { READY: 3, REGISTERED: 547 } });
  };
  try {
    const r = req("GET", "telemetry?limit=10");
    r.headers.set("Authorization", "Bearer caller-token");
    const res = await route.GET(r, { params: Promise.resolve({ path: ["telemetry"] }) });
    assert.equal(res.status, 200);
    assert.equal(seen.url, "https://backend.test/api/agent-live/telemetry");
    assert.equal(seen.headers.get("authorization"), "Bearer server-only-secret");
    assert.ok(!(await res.clone().text()).includes("server-only-secret"));
  } finally {
    globalThis.fetch = original;
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
    if (savedToken === undefined) delete process.env.MARKET_MIND_API_TOKEN; else process.env.MARKET_MIND_API_TOKEN = savedToken;
  }
});

test("agent-live proxy rejects oversized responses", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  process.env.MARKET_MIND_API_URL = "https://backend.test";
  const original = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ skills: "x".repeat(5_100_000) });
  try {
    const res = await route.GET(req("GET", "skills"), { params: Promise.resolve({ path: ["skills"] }) });
    assert.equal(res.status, 502);
  } finally {
    globalThis.fetch = original;
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
  }
});
