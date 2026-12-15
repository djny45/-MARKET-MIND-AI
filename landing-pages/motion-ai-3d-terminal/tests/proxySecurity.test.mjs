/**
 * Hardened research proxy: parameter validation, SSRF containment,
 * server-side credentials, timeouts and rate limiting.
 * Run with: npm test (Node type-stripping + ts-resolve hook).
 */
import test from "node:test";
import assert from "node:assert/strict";

const { GET } = await import("../src/app/api/proxy/route.ts");

function request(query) {
  return new Request(`http://terminal.test/api/proxy${query ? `?${query}` : ""}`);
}

async function body(response) {
  return response.json().catch(() => null);
}

test("missing or unknown endpoint is rejected with the allowlist", async () => {
  const missing = await GET(request(""));
  assert.equal(missing.status, 400);
  const missingBody = await body(missing);
  assert.equal(missingBody.error, "Unsupported endpoint");
  assert.ok(Array.isArray(missingBody.allowed));

  const unknown = await GET(request("endpoint=evil"));
  assert.equal(unknown.status, 400);
});

test("invalid symbol/interval parameters are rejected before any upstream call", async () => {
  const original = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async () => { calls += 1; throw new Error("must not be called"); };
  try {
    const traversal = await GET(request("endpoint=binance_depth&symbol=..%2Fetc%2Fpasswd"));
    assert.equal(traversal.status, 400);
    const badInterval = await GET(request("endpoint=binance_klines&symbol=BTCUSDT&interval=2m"));
    assert.equal(badInterval.status, 400);
    assert.equal(calls, 0);
  } finally {
    globalThis.fetch = original;
  }
});

test("valid endpoint calls only the fixed allowlisted upstream host", async () => {
  const original = globalThis.fetch;
  const seen = [];
  globalThis.fetch = async (url) => {
    seen.push(String(url));
    return new Response('{"ok":true}', { status: 200, headers: { "content-type": "application/json" } });
  };
  try {
    const response = await GET(request("endpoint=binance_depth&symbol=btcusdt"));
    assert.equal(response.status, 200);
    assert.deepEqual(seen, ["https://data-api.binance.vision/api/v3/depth?symbol=BTCUSDT&limit=20"]);
  } finally {
    globalThis.fetch = original;
  }
});

test("caller-supplied credential headers are never forwarded upstream", async () => {
  const original = globalThis.fetch;
  let sentHeaders = null;
  globalThis.fetch = async (_url, init) => {
    sentHeaders = new Headers(init.headers);
    return new Response("{}", { status: 200, headers: { "content-type": "application/json" } });
  };
  try {
    const req = request("endpoint=yahoo_quote&symbol=AAPL");
    req.headers.set("authorization", "Bearer attacker-token");
    await GET(req);
    assert.equal(sentHeaders.get("authorization"), null);
  } finally {
    globalThis.fetch = original;
  }
});

test("upstream timeout returns explicit 502, never cached/stale data", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () => {
    const error = new Error("aborted");
    error.name = "AbortError";
    throw error;
  };
  try {
    const response = await GET(request("endpoint=frankfurter_fx"));
    assert.equal(response.status, 502);
    const payload = await body(response);
    assert.equal(payload.error, "Upstream unavailable");
    assert.equal(payload.detail, "timeout");
  } finally {
    globalThis.fetch = original;
  }
});

test("rate limit blocks the 31st request within the window", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () => new Response("[]", { status: 200, headers: { "content-type": "application/json" } });
  try {
    let last = null;
    for (let i = 0; i < 31; i += 1) {
      const req = request("endpoint=binance_ticker&symbol=BTCUSDT");
      req.headers.set("x-forwarded-for", "test-rate-limit-client");
      last = await GET(req);
    }
    assert.equal(last.status, 429);
    assert.equal((await body(last)).error, "Rate limit exceeded");
  } finally {
    globalThis.fetch = original;
  }
});
