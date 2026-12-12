/**
 * Regression tests: research-bars direct Binance klines fallback.
 *
 * When the Worker history API is not configured, read-only GETs fall back
 * to keyless Binance public klines mapped to the requested interval.
 * Spacing mismatch is rejected wholesale (never relabelled), non-crypto
 * symbols produce no bars, and ingestion (POST) never falls back.
 * Run with: npm test (Node >= 22.18 type-stripping).
 */
import test from "node:test";
import assert from "node:assert/strict";

// Ensure the Worker path is unconfigured for these tests.
delete process.env.MARKET_MIND_HISTORY_API_URL;
delete process.env.MARKET_MIND_HISTORY_API_TOKEN;

const { readResearchBars, ingestResearchBars } = await import("../src/lib/researchBars.ts");

const START = Date.UTC(2026, 11, 1, 0, 0, 0);

function klines(spacingMs, count = 5) {
  return Array.from({ length: count }, (_, i) => {
    const open = 60000 + i * 100;
    return [
      START + i * spacingMs,
      String(open), String(open + 10), String(open - 5), String(open + 5), "1.5",
      START + (i + 1) * spacingMs - 1,
    ];
  });
}

function withFetch(handler, fn) {
  const original = globalThis.fetch;
  globalThis.fetch = handler;
  return Promise.resolve()
    .then(fn)
    .finally(() => { globalThis.fetch = original; });
}

test("unconfigured Worker falls back to validated Binance 4h klines", async () => {
  await withFetch(async (url, init) => {
    assert.match(String(url), /data-api\.binance\.vision\/api\/v3\/klines\?symbol=BTCUSDT&interval=4h/);
    assert.equal(init.redirect, "error");
    return { ok: true, status: 200, text: async () => JSON.stringify(klines(4 * 3600_000)), json: async () => klines(4 * 3600_000) };
  }, async () => {
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(result.available, true);
    assert.equal(result.dataOrigin, "binance-public-historical");
    assert.equal(result.bars.length, 5);
    assert.ok(result.bars.every((b) => b.source === "binance-public-klines" && b.status === "historical" && b.symbol === "BTCUSD"));
    assert.match(result.detail, /Direct Binance public historical klines/);
  });
});

test("spacing-mismatched klines are rejected, never relabelled", async () => {
  await withFetch(async () => ({
    ok: true, status: 200,
    text: async () => JSON.stringify(klines(3600_000)), json: async () => klines(3600_000),
  }), async () => {
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(result.available, false);
    assert.equal(result.bars.length, 0);
  });
});

test("non-crypto symbols produce no direct bars and no network call", async () => {
  let calls = 0;
  await withFetch(async () => { calls += 1; return { ok: true, status: 200, json: async () => [] }; }, async () => {
    const result = await readResearchBars(["AAPL"], "4h");
    assert.equal(result.available, false);
    assert.equal(calls, 0);
  });
});

test("ingestion (POST) never falls back to direct Binance", async () => {
  let calls = 0;
  await withFetch(async () => { calls += 1; return { ok: true, status: 200, json: async () => [] }; }, async () => {
    const result = await ingestResearchBars(["BTCUSD"], "4h", []);
    assert.equal(result.available, false);
    assert.equal(calls, 0);
  });
});
