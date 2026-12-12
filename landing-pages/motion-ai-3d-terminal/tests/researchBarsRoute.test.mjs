import test from "node:test";
import assert from "node:assert/strict";

process.env.MARKET_MIND_HISTORY_API_URL = "https://history.test";
process.env.MARKET_MIND_API_TOKEN = "backend-secret";
process.env.MARKET_MIND_HISTORY_API_TOKEN = "worker-secret";
process.env.TERMINAL_REFRESH_OPERATOR_TOKEN = "operator-secret";

const { GET } = await import("../src/app/api/research-bars/route.ts");

const validBar = {
  timestamp: "2026-12-07T00:00:00Z",
  retrieved_at: "2026-12-07T00:05:00Z",
  open: 100,
  high: 103,
  low: 99,
  close: 102,
  volume: 10,
  source: "binance-public",
  status: "historical",
};

function installFetch() {
  const calls = [];
  const original = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init });
    return Response.json({ symbol: "BTCUSD", interval: "4h", bars: [validBar] });
  };
  return { calls, restore: () => { globalThis.fetch = original; } };
}

function get(path, token) {
  const headers = {};
  if (token !== undefined) headers["x-terminal-operator-token"] = token;
  return GET(new Request(`http://terminal.test${path}`, { headers }));
}

test("research-bars refresh requires the operator credential", async () => {
  const mock = installFetch();
  try {
    const denied = await get("/api/research-bars?symbols=BTCUSD&interval=4h&refresh=true");
    assert.equal(denied.status, 403);
    assert.equal(mock.calls.length, 0);
    const text = await denied.text();
    assert.ok(!text.includes("backend-secret"));

    const wrong = await get(
      "/api/research-bars?symbols=BTCUSD&interval=4h&refresh=true", "wrong",
    );
    assert.equal(wrong.status, 403);
    assert.equal(mock.calls.length, 0);
  } finally {
    mock.restore();
  }
});

// Landed contract (PR #180 + #197 union): GET never ingests. An authorized
// refresh only re-reads stored D1 bars; ingestion is the separate POST
// route behind MARKET_MIND_INGEST_TOKEN. With an unapproved history host
// the library short-circuits to an explicit unavailable result (HTTP 200).
test("authorized refresh reads stored bars without ingesting or leaking tokens", async () => {
  const mock = installFetch();
  try {
    const response = await get(
      "/api/research-bars?symbols=BTCUSD&interval=4h&refresh=true", "operator-secret",
    );
    assert.equal(response.status, 200);
    assert.equal(mock.calls.length, 0, "GET must never POST ingestion upstream");
    const text = await response.text();
    assert.ok(!text.includes("backend-secret"));
    assert.ok(!text.includes("worker-secret"));
    assert.ok(!text.includes("operator-secret"));
  } finally {
    mock.restore();
  }
});

test("ordinary read-only refresh=false stays public", async () => {
  const mock = installFetch();
  try {
    const response = await get("/api/research-bars?symbols=BTCUSD&interval=4h&refresh=false");
    assert.equal(response.status, 200);
    assert.equal(mock.calls.length, 0, "unapproved history host must not be called");
    const text = await response.text();
    assert.ok(!text.includes("backend-secret"));
    assert.ok(!text.includes("worker-secret"));
  } finally {
    mock.restore();
  }
});

test("malformed symbol/interval input does not reach the worker", async () => {
  const mock = installFetch();
  try {
    const badSymbols = await get(
      "/api/research-bars?symbols=!!!&interval=4h&refresh=true", "operator-secret",
    );
    assert.equal(badSymbols.status, 200);
    assert.equal(mock.calls.length, 0);
    const badInterval = await get(
      "/api/research-bars?symbols=BTCUSD&interval=2m&refresh=true", "operator-secret",
    );
    assert.equal(badInterval.status, 400);
    assert.equal(mock.calls.length, 0);
  } finally {
    mock.restore();
  }
});
