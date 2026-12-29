import test from "node:test";
import assert from "node:assert/strict";

const route = await import("../src/app/api/quant/[...path]/route.ts");

function req(method, path, body) {
  return new Request(`http://terminal.test/api/quant/${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
}

test("quant proxy rejects unsupported endpoints and paths", async () => {
  const bad = await route.GET(req("GET", "capabilities/../../secret"), { params: Promise.resolve({ path: ["capabilities", "..", "..", "secret"] }) });
  assert.equal(bad.status, 400);
  const badPost = await route.POST(req("POST", "method/evil-call", {}), { params: Promise.resolve({ path: ["method", "evil-call"] }) });
  assert.equal(badPost.status, 400);
});

test("quant proxy forwards allowlisted GET with server-side token only", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  const savedToken = process.env.MARKET_MIND_API_TOKEN;
  process.env.MARKET_MIND_API_URL = "https://backend.test/";
  process.env.MARKET_MIND_API_TOKEN = "server-secret";
  const original = globalThis.fetch;
  let seen = null;
  globalThis.fetch = async (url, init) => {
    seen = { url: String(url), headers: new Headers(init.headers) };
    return Response.json({ count: 12, concepts: [] });
  };
  try {
    const res = await route.GET(req("GET", "concepts"), { params: Promise.resolve({ path: ["concepts"] }) });
    assert.equal(res.status, 200);
    assert.equal(seen.url, "https://backend.test/api/quant/concepts");
    assert.equal(seen.headers.get("authorization"), "Bearer server-secret");
  } finally {
    globalThis.fetch = original;
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
    if (savedToken === undefined) delete process.env.MARKET_MIND_API_TOKEN; else process.env.MARKET_MIND_API_TOKEN = savedToken;
  }
});

test("quant proxy forwards datasets/history query and binary export response", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  process.env.MARKET_MIND_API_URL = "https://backend.test";
  const original = globalThis.fetch;
  const seen = [];
  globalThis.fetch = async (url, init) => {
    seen.push({ url: String(url), method: init.method });
    if (init.method === "POST") {
      return new Response("%PDF-1.4\n%%EOF\n", {
        status: 200,
        headers: { "content-type": "application/pdf", "content-disposition": 'attachment; filename="r.pdf"' },
      });
    }
    return Response.json({ count: 20, closes: [1, 2, 3] });
  };
  try {
    const hist = await route.GET(
      new Request("http://terminal.test/api/quant/datasets/history?symbol=AAPL&interval=1d&evil=1"),
      { params: Promise.resolve({ path: ["datasets", "history"] }) },
    );
    assert.equal(hist.status, 200);
    assert.equal(seen[0].url, "https://backend.test/api/quant/datasets/history?symbol=AAPL&interval=1d");
    const exp = await route.POST(
      new Request("http://terminal.test/api/quant/export", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: '{"result":{}}',
      }),
      { params: Promise.resolve({ path: ["export"] }) },
    );
    assert.equal(exp.status, 200);
    assert.equal(exp.headers.get("content-type"), "application/pdf");
  } finally {
    globalThis.fetch = original;
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
  }
});

test("quant proxy rejects invalid JSON body before reaching backend", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  process.env.MARKET_MIND_API_URL = "https://backend.test";
  try {
    const res = await route.POST(req("POST", "run", {}), { params: Promise.resolve({ path: ["run"] }) });
    // Valid JSON reaches upstream; malformed JSON is rejected locally.
    const malformed = new Request("http://terminal.test/api/quant/run", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{bad",
    });
    const badRes = await route.POST(malformed, { params: Promise.resolve({ path: ["run"] }) });
    assert.equal(badRes.status, 400);
    assert.ok([200, 503].includes(res.status));
  } finally {
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
  }
});

test("quant proxy rejects oversized upstream responses", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  process.env.MARKET_MIND_API_URL = "https://backend.test";
  const original = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ results: "x".repeat(5_100_000) });
  try {
    const res = await route.GET(req("GET", "capabilities"), { params: Promise.resolve({ path: ["capabilities"] }) });
    assert.equal(res.status, 502);
    assert.equal((await res.json()).detail, "Research response too large");
  } finally {
    globalThis.fetch = original;
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
  }
});
