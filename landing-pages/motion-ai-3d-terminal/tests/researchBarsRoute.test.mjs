import test from "node:test";
import assert from "node:assert/strict";

process.env.MARKET_MIND_HISTORY_API_URL = "https://history.test";
process.env.MARKET_MIND_API_TOKEN = "backend-secret";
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

test("authorized refresh POSTs upstream with the server token hidden from the caller", async () => {
  const mock = installFetch();
  try {
    const response = await get(
      "/api/research-bars?symbols=BTCUSD&interval=4h&refresh=true", "operator-secret",
    );
    assert.equal(response.status, 200);
    assert.equal(mock.calls.length, 1);
    assert.equal(mock.calls[0].init.method, "POST");
    assert.ok(mock.calls[0].url.startsWith("https://history.test/api/terminal/research-bars?"));
    assert.equal(mock.calls[0].init.headers.Authorization, "Bearer backend-secret");
    const text = await response.text();
    assert.ok(!text.includes("backend-secret"));
    assert.ok(!text.includes("operator-secret"));
  } finally {
    mock.restore();
  }
});

test("ordinary read-only refresh=false stays public and uses GET", async () => {
  const mock = installFetch();
  try {
    const response = await get("/api/research-bars?symbols=BTCUSD&interval=4h&refresh=false");
    assert.equal(response.status, 200);
    assert.equal(mock.calls.length, 1);
    assert.equal(mock.calls[0].init.method, "GET");
    assert.ok(mock.calls[0].url.includes("/api/terminal/bars/history?"));
    const text = await response.text();
    assert.ok(!text.includes("backend-secret"));
  } finally {
    mock.restore();
  }
});

test("malformed symbol/interval input does not reach the backend", async () => {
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
    assert.equal(badInterval.status, 200);
    assert.equal(mock.calls.length, 0);
  } finally {
    mock.restore();
  }
});
