/**
 * Regression tests for the direct public-provider quote bridge.
 *
 * Valid provider responses become verified quotes; stale, malformed or
 * failed responses become UNAVAILABLE rows — never fabricated prices.
 * Yahoo is never labelled LIVE. Redirects must never be followed.
 * Run with: npm test (Node >= 22.18 type-stripping).
 */
import test from "node:test";
import assert from "node:assert/strict";

const { parseBinanceTicker, parseYahooMeta, parseYahooQuote, fetchDirectFiveMarket, CRYPTO_SPECS, YAHOO_SPECS } =
  await import("../src/lib/directQuotes.ts");

const NOW = new Date("2026-12-12T13:00:00.000Z");

function binanceRow(overrides = {}) {
  return {
    symbol: "BTCUSDT",
    lastPrice: "47932.27000000",
    priceChangePercent: "2.474",
    closeTime: NOW.getTime() - 1000,
    ...overrides,
  };
}

test("fresh Binance ticker becomes a LIVE quote with provenance when operator-attested", () => {
  const quote = parseBinanceTicker(binanceRow(), CRYPTO_SPECS[0], NOW, {
    attestedSources: new Set(["binance-public-spot"]),
  });
  assert.equal(quote.status, "LIVE");
  assert.equal(quote.last, 47932.27);
  assert.equal(quote.change_pct, 2.474);
  assert.equal(quote.source, "binance-public-spot");
  assert.equal(quote.currency, "USDT");
  assert.equal(quote.retrieved_at, NOW.toISOString());
  assert.ok(Date.parse(quote.timestamp) <= NOW.getTime());
});

test("stale Binance ticker is refused, never presented as current", () => {
  const quote = parseBinanceTicker(binanceRow({ closeTime: NOW.getTime() - 3_600_000 }), CRYPTO_SPECS[0], NOW);
  assert.equal(quote.status, "UNAVAILABLE");
  assert.equal(quote.last, null);
  assert.match(quote.reason, /stale/);
});

test("malformed Binance price is refused", () => {
  const quote = parseBinanceTicker(binanceRow({ lastPrice: "not-a-number" }), CRYPTO_SPECS[0], NOW);
  assert.equal(quote.status, "UNAVAILABLE");
  assert.equal(quote.last, null);
});

test("wrong-symbol Binance row is refused", () => {
  const quote = parseBinanceTicker(binanceRow({ symbol: "ETHUSDT" }), CRYPTO_SPECS[0], NOW);
  assert.equal(quote.status, "UNAVAILABLE");
});

function yahooPayload(metaOverrides = {}) {
  return {
    chart: {
      result: [{
        meta: {
          currency: "USD",
          symbol: "AAPL",
          exchangeName: "NMS",
          fullExchangeName: "NasdaqGS",
          regularMarketPrice: 338.65,
          regularMarketTime: NOW.getTime() / 1000 - 60,
          regularMarketChangePercent: -0.814,
          marketState: "REGULAR",
          ...metaOverrides,
        },
      }],
    },
  };
}

test("Yahoo REGULAR session becomes DELAYED, never LIVE", () => {
  const spec = YAHOO_SPECS.find((s) => s.display === "AAPL");
  const quote = parseYahooMeta(yahooPayload(), spec, NOW);
  assert.equal(quote.status, "DELAYED");
  assert.equal(quote.last, 338.65);
  assert.equal(quote.currency, "USD");
  assert.equal(quote.exchange, "NasdaqGS");
  assert.equal(quote.source, "yahoo-finance-chart");
});

test("Yahoo CLOSED session becomes HISTORICAL last close", () => {
  const spec = YAHOO_SPECS.find((s) => s.display === "AAPL");
  const quote = parseYahooMeta(yahooPayload({ marketState: "CLOSED" }), spec, NOW);
  assert.equal(quote.status, "HISTORICAL");
  assert.equal(quote.last, 338.65);
});

test("Yahoo v7 quote row parses with marketState source label", () => {
  const spec = YAHOO_SPECS.find((s) => s.display === "AAPL");
  const row = {
    symbol: "AAPL", regularMarketPrice: 338.65, currency: "USD",
    fullExchangeName: "NasdaqGS", marketState: "REGULAR",
    regularMarketTime: NOW.getTime() / 1000 - 60, regularMarketChangePercent: -0.814,
  };
  const quote = parseYahooQuote(row, spec, NOW);
  assert.equal(quote.status, "DELAYED");
  assert.equal(quote.source, "yahoo-finance-quote");
  assert.equal(quote.exchange, "NasdaqGS");
});

test("Yahoo missing price is refused", () => {
  const spec = YAHOO_SPECS.find((s) => s.display === "AAPL");
  const quote = parseYahooMeta(yahooPayload({ regularMarketPrice: undefined }), spec, NOW);
  assert.equal(quote.status, "UNAVAILABLE");
  assert.equal(quote.last, null);
});

test("Yahoo without marketState labels by freshness: fresh DELAYED, old HISTORICAL", () => {
  const spec = YAHOO_SPECS.find((s) => s.display === "AAPL");
  const fresh = parseYahooMeta(yahooPayload({ marketState: undefined }), spec, NOW);
  assert.equal(fresh.status, "DELAYED");
  const old = parseYahooMeta(
    yahooPayload({ marketState: undefined, regularMarketTime: NOW.getTime() / 1000 - 16 * 3600 }),
    spec, NOW,
  );
  assert.equal(old.status, "HISTORICAL");
});

test("fetchDirectFiveMarket returns usable quotes and blocks redirects", async () => {
  const originalFetch = globalThis.fetch;
  const seenRedirectModes = [];
  globalThis.fetch = async (url, init) => {
    seenRedirectModes.push(init?.redirect);
    const text = String(url);
    if (text.includes("fc.yahoo.com")) {
      return new Response("", { status: 200, headers: { "set-cookie": "A1=test-cookie; Path=/; HttpOnly" } });
    }
    if (text.includes("/v1/test/getcrumb")) {
      assert.ok(String(init?.headers?.Cookie ?? init?.headers?.cookie ?? "").includes("A1=test-cookie"), "crumb call must carry bootstrap cookie");
      return new Response("crumb123", { status: 200 });
    }
    if (text.includes("/v7/finance/quote")) {
      assert.ok(text.includes("crumb=crumb123"), "quote call must carry crumb");
      const symbols = decodeURIComponent(text.split("symbols=")[1].split("&")[0]).split(",");
      return Response.json({ quoteResponse: { result: symbols.map((symbol) => ({
        symbol, currency: "USD", fullExchangeName: "NasdaqGS", marketState: "REGULAR",
        regularMarketPrice: 100, regularMarketTime: Date.now() / 1000 - 60, regularMarketChangePercent: 0.5,
      })) } });
    }
    const body = text.includes("data-api.binance.vision")
      ? CRYPTO_SPECS.map((s) => binanceRow({ symbol: s.provider, closeTime: Date.now() - 1000 }))
      : { chart: { result: [{ meta: {
          currency: "USD",
          symbol: decodeURIComponent(text.split("/chart/")[1].split("?")[0]),
          exchangeName: "NMS",
          fullExchangeName: "NasdaqGS",
          regularMarketPrice: 100,
          regularMarketTime: Date.now() / 1000 - 60,
          regularMarketChangePercent: 0.5,
          marketState: "REGULAR",
        } }] } };
    return { ok: true, status: 200, json: async () => body };
  };
  try {
    const result = await fetchDirectFiveMarket();
    const usable = result.markets.flatMap((m) => m.quotes).filter((q) => q.status !== "UNAVAILABLE");
    assert.ok(usable.length >= 4, `expected usable quotes, got ${usable.length}`);
    assert.ok(usable.some((q) => q.source === "binance-public-spot" && q.status === "DELAYED"));
    assert.ok(usable.some((q) => q.source === "yahoo-finance-quote" && q.status === "DELAYED"));
    assert.ok(seenRedirectModes.length > 0);
    // Every provider call blocks redirects; the sole exception is the fixed
    // fc.yahoo.com cookie bootstrap, which legitimately follows redirects.
    const follows = seenRedirectModes.filter((mode) => mode === "follow");
    assert.equal(follows.length, 1, "only the fc.yahoo.com bootstrap may follow redirects");
    assert.ok(seenRedirectModes.filter((mode) => mode !== "follow").every((mode) => mode === "error"), "provider calls must block redirects (mode=error)");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("provider failure yields UNAVAILABLE rows, never fabricated prices", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => { throw new Error("network down"); };
  try {
    const result = await fetchDirectFiveMarket();
    const quotes = result.markets.flatMap((m) => m.quotes);
    assert.ok(quotes.length > 0);
    assert.ok(quotes.every((q) => q.status === "UNAVAILABLE" && q.last === null));
  } finally {
    globalThis.fetch = originalFetch;
  }
});
