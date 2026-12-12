/**
 * Regression tests for shared quote-state synchronization.
 *
 * The shell, ticker tape, market strip, watchlist and five-market board
 * must all consume the same validated quote state: valid provider quotes
 * populate the global overview even when the agent snapshot is
 * unavailable, one bad instrument never blanks the rest, and LIVE vs
 * HISTORICAL labels are never converted.
 * Run with: npm test (Node >= 22.18 type-stripping).
 */
import test from "node:test";
import assert from "node:assert/strict";

const { normalizeFiveMarketPayload, usableQuotes, quotesToInstruments, deriveConnection } =
  await import("../src/lib/quoteState.ts");

const NOW = "2026-12-12T13:00:00.000Z";
const EVENT = "2026-12-12T12:59:00.000Z";

function quote(symbol, overrides = {}) {
  return {
    symbol, name: symbol, market_group: "crypto", currency: "USDT",
    last: 100, price: 100, change_pct: 1.5,
    timestamp: EVENT, retrieved_at: NOW, status: "LIVE",
    source: "binance-public-spot", stale: false, ...overrides,
  };
}

function payload(quotesByGroup) {
  return {
    generated_at: NOW,
    markets: Object.entries(quotesByGroup).map(([group, quotes]) => ({
      market_group: group, market_status: "open", headline: "ok", quotes,
    })),
  };
}

test("17 valid quotes produce a populated global overview", () => {
  const groups = {
    crypto: [quote("BTCUSD"), quote("ETHUSD"), quote("SOLUSD"), quote("BNBUSD")],
    us: ["AAPL", "MSFT", "SPX", "NDX"].map((s) => quote(s, {
      market_group: "us", currency: "USD", status: "HISTORICAL", source: "yahoo-finance-quote",
      timestamp: "2026-12-11T21:00:00.000Z",
    })),
    india: ["NIFTY", "RELIANCE", "TCS"].map((s) => quote(s, {
      market_group: "india", currency: "INR", status: "HISTORICAL", source: "yahoo-finance-chart",
    })),
    forex: ["EURUSD", "GBPUSD", "USDJPY"].map((s) => quote(s, {
      market_group: "forex", currency: "USD", status: "DELAYED", source: "yahoo-finance-chart",
    })),
    commodities: ["XAUUSD", "XAGUSD", "XTIUSD"].map((s) => quote(s, {
      market_group: "commodities", currency: "USD", status: "HISTORICAL", source: "yahoo-finance-quote",
    })),
  };
  const data = normalizeFiveMarketPayload(payload(groups));
  assert.equal(data.totals.quotes, 17);
  assert.equal(data.totals.usable, 17);
  const instruments = quotesToInstruments(usableQuotes(data));
  assert.equal(instruments.length, 17);
  assert.ok(instruments.every((i) => i.price > 0 && i.currency));
  // Commodity quotes map onto their specific market keys, not a generic bucket.
  assert.equal(instruments.find((i) => i.symbol === "XAUUSD").market, "gold");
  assert.equal(instruments.find((i) => i.symbol === "XAGUSD").market, "silver");
  assert.equal(instruments.find((i) => i.symbol === "XTIUSD").market, "crude");
  assert.equal(instruments.find((i) => i.symbol === "BTCUSD").kind, "LIVE");
  assert.equal(instruments.find((i) => i.symbol === "AAPL").kind, "HISTORICAL");
});

test("one unavailable instrument does not blank the others", () => {
  const data = normalizeFiveMarketPayload(payload({
    crypto: [
      quote("BTCUSD"),
      quote("ETHUSD", { source: null }),
      quote("SOLUSD", { timestamp: "not-a-date" }),
    ],
  }));
  assert.equal(data.totals.usable, 1);
  assert.equal(data.totals.unavailable, 2);
  const usable = usableQuotes(data);
  assert.deepEqual(usable.map((q) => q.symbol), ["BTCUSD"]);
});

test("LIVE and HISTORICAL labels are preserved, never converted", () => {
  const data = normalizeFiveMarketPayload(payload({
    crypto: [quote("BTCUSD", { status: "LIVE" })],
    us: [quote("AAPL", { market_group: "us", status: "HISTORICAL", currency: "USD" })],
  }));
  const bySymbol = Object.fromEntries(usableQuotes(data).map((q) => [q.symbol, q.status]));
  assert.equal(bySymbol.BTCUSD, "LIVE");
  assert.equal(bySymbol.AAPL, "HISTORICAL");
});

test("empty provider response remains explicitly unavailable", () => {
  const data = normalizeFiveMarketPayload(payload({ crypto: [], us: [] }));
  assert.equal(data.totals.usable, 0);
  assert.equal(usableQuotes(data).length, 0);
  assert.equal(quotesToInstruments(usableQuotes(data)).length, 0);
});

test("agent snapshot outage does not invalidate valid market quotes", () => {
  assert.equal(
    deriveConnection({ usableCount: 17, fiveMarketFetchFailed: false, snapshotUnavailable: true }),
    "available",
  );
  assert.equal(
    deriveConnection({ usableCount: 0, fiveMarketFetchFailed: true, snapshotUnavailable: true }),
    "offline",
  );
  assert.equal(
    deriveConnection({ usableCount: 0, fiveMarketFetchFailed: false, snapshotUnavailable: true }),
    "unavailable",
  );
});
