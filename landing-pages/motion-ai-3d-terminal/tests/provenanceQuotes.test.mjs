/**
 * Issue #145 regression tests: provenance-labelled market quotes, attestation
 * gating, stale quote refusal, currency/unit mismatch rejection, and MCX /
 * ambiguous-alias exclusion.
 */
import test from "node:test";
import assert from "node:assert/strict";

const {
  parseBinanceTicker,
  parseYahooMeta,
  isExcludedOrAmbiguousSymbol,
  CRYPTO_SPECS,
  YAHOO_SPECS,
} = await import("../src/lib/directQuotes.ts");
const { hasValidProvenance, normalizeFiveMarketPayload } = await import("../src/lib/quoteState.ts");

const NOW = new Date("2026-12-29T12:00:00.000Z");

test("unattested fresh Binance ticker is never labelled LIVE", () => {
  const quote = parseBinanceTicker(
    { symbol: "BTCUSDT", lastPrice: "95000.50", priceChangePercent: "1.2", closeTime: NOW.getTime() - 2000 },
    CRYPTO_SPECS[0],
    NOW,
    { attestedSources: new Set() },
  );
  assert.notEqual(quote.status, "LIVE");
  assert.equal(quote.status, "DELAYED");
  assert.equal(quote.source, "binance-public-spot");
  assert.equal(quote.freshness_seconds, 2);
  assert.match(quote.reason ?? "", /attestation/i);
  assert.ok(quote.price_unit?.includes("USDT"));
});

test("Yahoo currency mismatch fails closed to UNAVAILABLE", () => {
  const aapl = YAHOO_SPECS.find((s) => s.display === "AAPL");
  const quote = parseYahooMeta(
    {
      chart: {
        result: [{
          meta: {
            currency: "EUR",
            symbol: "AAPL",
            exchangeName: "NMS",
            fullExchangeName: "NasdaqGS",
            regularMarketPrice: 250.0,
            regularMarketTime: NOW.getTime() / 1000 - 60,
            marketState: "REGULAR",
          },
        }],
      },
    },
    aapl,
    NOW,
  );
  assert.equal(quote.status, "UNAVAILABLE");
  assert.equal(quote.last, null);
  assert.match(quote.reason ?? "", /Currency\/unit mismatch/);
});

test("NSE instrument rejects USD currency mismatch", () => {
  const reliance = YAHOO_SPECS.find((s) => s.display === "RELIANCE");
  const quote = parseYahooMeta(
    {
      chart: {
        result: [{
          meta: {
            currency: "USD",
            symbol: "RELIANCE.NS",
            exchangeName: "NSI",
            fullExchangeName: "NSE",
            regularMarketPrice: 1221.0,
            regularMarketTime: NOW.getTime() / 1000 - 60,
            marketState: "CLOSED",
          },
        }],
      },
    },
    reliance,
    NOW,
  );
  assert.equal(quote.status, "UNAVAILABLE");
  assert.match(quote.reason ?? "", /expected INR, got USD/);
});

test("ambiguous WTI alias and MCX contract conversions are explicitly excluded", () => {
  assert.equal(isExcludedOrAmbiguousSymbol("WTI"), true);
  assert.equal(isExcludedOrAmbiguousSymbol("MCX:GOLD"), true);
  assert.equal(isExcludedOrAmbiguousSymbol("GOLD_MCX"), true);
  assert.equal(isExcludedOrAmbiguousSymbol("AAPL"), false);
  assert.equal(isExcludedOrAmbiguousSymbol("XAUUSD"), false);

  const normalized = normalizeFiveMarketPayload({
    generated_at: NOW.toISOString(),
    markets: [{
      market_group: "commodities",
      market_status: "live",
      headline: "Commodities",
      quotes: [
        {
          symbol: "WTI",
          name: "Ambiguous WTI",
          currency: "USD",
          last: 72.5,
          status: "LIVE",
          source: "test-feed",
          timestamp: new Date(NOW.getTime() - 1000).toISOString(),
          retrieved_at: NOW.toISOString(),
        },
        {
          symbol: "MCX:GOLD",
          name: "Unverified MCX Gold",
          currency: "INR",
          last: 76000,
          status: "LIVE",
          source: "test-feed",
          timestamp: new Date(NOW.getTime() - 1000).toISOString(),
          retrieved_at: NOW.toISOString(),
        },
      ],
    }],
  });
  for (const q of normalized.markets[0].quotes) {
    assert.equal(q.status, "UNAVAILABLE");
    assert.equal(q.last, null);
    assert.match(q.reason ?? "", /Ambiguous alias|MCX/);
  }
});

test("stale quote is downgraded to UNAVAILABLE and counted in totals.stale", () => {
  const normalized = normalizeFiveMarketPayload({
    generated_at: NOW.toISOString(),
    markets: [{
      market_group: "us",
      market_status: "delayed",
      headline: "US",
      quotes: [{
        symbol: "AAPL",
        name: "Apple Inc.",
        currency: "USD",
        last: 250.0,
        status: "DELAYED",
        source: "yahoo-finance-chart",
        timestamp: new Date(NOW.getTime() - 60_000).toISOString(),
        retrieved_at: NOW.toISOString(),
        stale: true,
        reason: "Quote exceeded max age",
      }],
    }],
  });
  const q = normalized.markets[0].quotes[0];
  assert.equal(q.status, "UNAVAILABLE");
  assert.equal(q.stale, true);
  assert.equal(q.last, null);
  assert.equal(normalized.totals.stale, 1);
  assert.equal(q.reason, "Quote exceeded max age");
});

test("SYNTHETIC or simulated status is never accepted as operational live provenance", () => {
  assert.equal(
    hasValidProvenance({
      symbol: "AAPL",
      name: "Apple Inc.",
      market_group: "us",
      currency: "USD",
      last: 250.0,
      price: 250.0,
      change_pct: 0.5,
      timestamp: new Date(NOW.getTime() - 1000).toISOString(),
      retrieved_at: NOW.toISOString(),
      status: "SYNTHETIC",
      source: "demo-sim",
    }),
    false,
  );
});
