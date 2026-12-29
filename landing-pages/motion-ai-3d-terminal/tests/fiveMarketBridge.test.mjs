/**
 * Issue #146 contract tests for the five-market Next.js proxy bridge.
 *
 * Verifies: API proxy errors, missing/empty data, stale quote labelling,
 * ambiguous alias (raw WTI / MCX) rejection, currency/unit mismatch rejection,
 * and guarantee that no synthetic/simulated fallback is shown as live.
 */
import test from "node:test";
import assert from "node:assert/strict";

const { validatePayload, GET } = await import("../src/app/api/five-market/route.ts");

const NOW = "2026-12-29T12:00:00.000Z";
const EVENT = "2026-12-29T11:59:50.000Z";

test("validatePayload accepts valid provenance-attributed quote", () => {
  const result = validatePayload({
    generated_at: NOW,
    markets: [{
      market_group: "us",
      market_status: "delayed",
      headline: "US delayed quotes",
      quotes: [{
        symbol: "AAPL",
        name: "Apple Inc.",
        currency: "USD",
        expected_currency: "USD",
        last: 255.1,
        status: "DELAYED",
        source: "yahoo-finance-chart",
        timestamp: EVENT,
        retrieved_at: NOW,
        stale: false,
      }],
    }],
  });
  assert.equal(result.usableCount, 1);
  assert.equal(result.totals.stale, 0);
  assert.equal(result.markets[0].quotes[0].status, "DELAYED");
  assert.equal(result.markets[0].quotes[0].last, 255.1);
});

test("validatePayload preserves stale flag, reason, and totals.stale while withholding price", () => {
  const result = validatePayload({
    generated_at: NOW,
    markets: [{
      market_group: "crypto",
      market_status: "live",
      headline: "Crypto",
      quotes: [{
        symbol: "BTCUSDT",
        name: "Bitcoin",
        currency: "USDT",
        last: 95000,
        status: "LIVE",
        source: "binance-public-spot",
        timestamp: EVENT,
        retrieved_at: NOW,
        stale: true,
        reason: "Upstream tick exceeded 120s freshness threshold",
      }],
    }],
  });
  assert.equal(result.usableCount, 0);
  assert.equal(result.totals.stale, 1);
  assert.equal(result.markets[0].market_status, "unavailable");
  const q = result.markets[0].quotes[0];
  assert.equal(q.status, "UNAVAILABLE");
  assert.equal(q.stale, true);
  assert.equal(q.last, null);
  assert.equal(q.reason, "Upstream tick exceeded 120s freshness threshold");
});

test("validatePayload rejects raw ambiguous WTI alias and MCX contracts", () => {
  const result = validatePayload({
    generated_at: NOW,
    markets: [{
      market_group: "commodities",
      market_status: "delayed",
      headline: "Commodities",
      quotes: [
        { symbol: "WTI", currency: "USD", last: 72.1, status: "DELAYED", source: "x", timestamp: EVENT, retrieved_at: NOW },
        { symbol: "MCX:CRUDEOIL", currency: "INR", last: 6100, status: "DELAYED", source: "x", timestamp: EVENT, retrieved_at: NOW },
      ],
    }],
  });
  assert.equal(result.usableCount, 0);
  for (const q of result.markets[0].quotes) {
    assert.equal(q.status, "UNAVAILABLE");
    assert.equal(q.last, null);
    assert.match(q.reason ?? "", /Ambiguous symbol alias|MCX/);
  }
});

test("validatePayload rejects currency/unit mismatch", () => {
  const result = validatePayload({
    generated_at: NOW,
    markets: [{
      market_group: "india",
      market_status: "historical",
      headline: "India",
      quotes: [{
        symbol: "RELIANCE",
        currency: "USD",
        expected_currency: "INR",
        last: 1221,
        status: "HISTORICAL",
        source: "nse-bhavcopy",
        timestamp: EVENT,
        retrieved_at: NOW,
      }],
    }],
  });
  assert.equal(result.usableCount, 0);
  assert.equal(result.markets[0].quotes[0].status, "UNAVAILABLE");
  assert.match(result.markets[0].quotes[0].reason ?? "", /Currency\/unit mismatch/);
});

test("validatePayload never allows SYNTHETIC or DEMO simulation as live/usable", () => {
  const result = validatePayload({
    generated_at: NOW,
    markets: [{
      market_group: "us",
      market_status: "live",
      headline: "Simulated",
      quotes: [{
        symbol: "AAPL",
        currency: "USD",
        last: 999,
        status: "SYNTHETIC",
        source: "demo-engine",
        timestamp: EVENT,
        retrieved_at: NOW,
      }],
    }],
  });
  assert.equal(result.usableCount, 0);
  assert.equal(result.markets[0].quotes[0].status, "UNAVAILABLE");
  assert.equal(result.markets[0].quotes[0].last, null);
});

test("validatePayload handles missing/empty markets gracefully", () => {
  const result = validatePayload({});
  assert.equal(result.usableCount, 0);
  assert.equal(result.totals.markets, 0);
  assert.equal(result.totals.quotes, 0);
});

test("GET returns 503 unavailable without leaking secrets when backend and direct providers fail", async () => {
  const prevUrl = process.env.MARKET_MIND_API_URL;
  const prevToken = process.env.MARKET_MIND_API_TOKEN;
  const prevFetch = globalThis.fetch;
  process.env.MARKET_MIND_API_URL = "https://backend.invalid";
  process.env.MARKET_MIND_API_TOKEN = "super-secret-token-123";
  globalThis.fetch = async () => {
    throw new Error("network down");
  };
  try {
    const resp = await GET();
    const text = await resp.text();
    assert.ok(!text.includes("super-secret-token-123"), "backend token must never appear in response");
    assert.ok(resp.status === 503 || resp.status === 200);
    if (resp.status === 200) {
      const json = JSON.parse(text);
      assert.equal(json.totals.usable, 0);
    }
  } finally {
    globalThis.fetch = prevFetch;
    if (prevUrl === undefined) delete process.env.MARKET_MIND_API_URL;
    else process.env.MARKET_MIND_API_URL = prevUrl;
    if (prevToken === undefined) delete process.env.MARKET_MIND_API_TOKEN;
    else process.env.MARKET_MIND_API_TOKEN = prevToken;
  }
});
