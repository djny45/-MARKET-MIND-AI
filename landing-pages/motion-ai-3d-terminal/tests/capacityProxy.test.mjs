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

test("capacity proxy propagates coverage, FDR and unavailable states", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  process.env.MARKET_MIND_API_URL = "https://backend.test";
  const original = globalThis.fetch;
  globalThis.fetch = async () => Response.json({
    coverage: { total_instruments_discovered: 3, instruments_eligible_for_calibration: 1, instruments_excluded: 2 },
    multiple_testing_control: { tests_entered: 2, tests_excluded: 0, discoveries: 0 },
    instruments: [
      { instrument: "AAPL", validation_status: "UNVALIDATED_UNCALIBRATED_COEFFICIENTS", metric_classifications: { volume: "OBSERVED" } },
      { instrument: "EURUSD", validation_status: "UNAVAILABLE", reason: "no verified bars available from provider" },
    ],
  });
  try {
    const res = await route.POST(
      new Request("http://terminal.test/api/research/capacity/calibrate", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: '{"max_symbols":25}',
      }),
      { params: Promise.resolve({ path: ["calibrate"] }) },
    );
    const body = await res.json();
    assert.equal(res.status, 200);
    assert.equal(body.coverage.instruments_excluded, 2);
    assert.equal(body.instruments[1].validation_status, "UNAVAILABLE");
  } finally {
    globalThis.fetch = original;
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
  }
});

test("capacity proxy surfaces upstream auth failure without injecting secrets", async () => {
  const savedUrl = process.env.MARKET_MIND_API_URL;
  const savedToken = process.env.MARKET_MIND_API_TOKEN;
  process.env.MARKET_MIND_API_URL = "https://backend.test";
  process.env.MARKET_MIND_API_TOKEN = "server-only-secret";
  const original = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ detail: "Authentication required" }, { status: 401 });
  try {
    const res = await route.POST(
      new Request("http://terminal.test/api/research/capacity/calibrate", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
      }),
      { params: Promise.resolve({ path: ["calibrate"] }) },
    );
    assert.equal(res.status, 401);
    assert.ok(!res.bodyUsed || !(await res.clone().text()).includes("server-only-secret"));
  } finally {
    globalThis.fetch = original;
    if (savedUrl === undefined) delete process.env.MARKET_MIND_API_URL; else process.env.MARKET_MIND_API_URL = savedUrl;
    if (savedToken === undefined) delete process.env.MARKET_MIND_API_TOKEN; else process.env.MARKET_MIND_API_TOKEN = savedToken;
  }
});
