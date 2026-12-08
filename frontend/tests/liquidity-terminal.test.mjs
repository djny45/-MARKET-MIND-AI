import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

import {
  flattenQuotes,
  formatAge,
  formatChangePct,
  formatPrice,
  heatmapCells,
  marketQuotes,
  normalizeApiBase,
  observationRows,
  priceSeriesFromBars,
  priceSeriesFromTrades,
  sortMovers,
  statusClass,
  statusLabel,
} from "../public/liquidity-terminal.js";

const snapshot = {
  markets: [
    {
      market_group: "crypto",
      quotes: [
        { symbol: "BTCUSDT", market_group: "crypto", last: 64000, change_pct: 1.2, status: "live", source: "binance_spot_public_aggTrade" },
        { symbol: "ETHUSDT", market_group: "crypto", last: 3200, change_pct: -2.5, status: "live", source: "binance_spot_public_aggTrade" },
      ],
    },
    {
      market_group: "forex",
      quotes: [
        { symbol: "EURUSD", market_group: "forex", last: 1.08, change_pct: null, status: "historical", source: "ecb-reference-rates" },
      ],
    },
  ],
};

test("normalizes API base to an HTTP origin", () => {
  assert.equal(normalizeApiBase("https://api.example.com/path"), "https://api.example.com");
  assert.equal(normalizeApiBase("javascript:alert(1)"), "http://127.0.0.1:8000");
  assert.equal(normalizeApiBase(""), "http://127.0.0.1:8000");
});

test("uses the serving origin as the API base outside loopback", async () => {
  const previous = globalThis.window;
  globalThis.window = {
    location: {
      protocol: "https:",
      hostname: "terminal.example.com",
      origin: "https://terminal.example.com",
    },
  };
  try {
    const module = await import(`../public/liquidity-terminal.js?prod=${Date.now()}`);
    assert.equal(module.DEFAULT_API, "https://terminal.example.com");
    assert.equal(module.normalizeApiBase(""), "https://terminal.example.com");
  } finally {
    if (previous === undefined) delete globalThis.window;
    else globalThis.window = previous;
  }
});

test("formats unavailable values without inventing numbers", () => {
  assert.equal(formatPrice(null), "—");
  assert.equal(formatPrice(undefined), "—");
  assert.equal(formatAge(null), "—");
  assert.equal(formatChangePct(null), "—");
  assert.equal(formatChangePct(undefined), "—");
  assert.equal(formatChangePct(""), "—");
  assert.equal(formatChangePct("not-a-number"), "—");
  assert.equal(formatChangePct(0), "+0.00%");
  assert.equal(formatChangePct(-1.25), "-1.25%");
  assert.equal(statusLabel("LIVE"), "LIVE");
  assert.equal(statusLabel("unknown"), "UNAVAILABLE");
  assert.equal(statusClass("live"), "text-mmt-green");
});

test("flattens and filters provider quotes", () => {
  const all = flattenQuotes(snapshot);
  assert.equal(all.length, 3);
  assert.equal(marketQuotes(snapshot, "forex").length, 1);
  assert.deepEqual(sortMovers(all).map((quote) => quote.symbol), ["ETHUSDT", "BTCUSDT", "EURUSD"]);
});

test("derives heatmap cells from actual order-book metrics", () => {
  const depth = {
    metrics: {
      heatmap: [
        { price_low: 99, price_high: 100, bid_volume: 2, ask_volume: 0, total_volume: 2, level_count: 1 },
        { price_low: 100, price_high: 101, bid_volume: 0, ask_volume: 3, total_volume: 3, level_count: 1 },
      ],
    },
  };
  assert.deepEqual(heatmapCells(depth), depth.metrics.heatmap);
  assert.deepEqual(heatmapCells({}), []);
});

test("maps observations and price series without fallback values", () => {
  const research = {
    observations: [
      { kind: "observation", topic: "spread", statement: "Observed spread", evidence: { spread: 0.5 } },
    ],
  };
  assert.deepEqual(observationRows(research), [
    { kind: "observation", topic: "spread", statement: "Observed spread", evidence: { spread: 0.5 } },
  ]);
  assert.deepEqual(priceSeriesFromTrades([
    { timestamp: "2026-12-04T00:00:00Z", price: 100 },
    { timestamp: "2026-12-04T00:00:01Z", price: 0 },
  ]), [{ timestamp: "2026-12-04T00:00:00Z", price: 100 }]);
  assert.deepEqual(priceSeriesFromBars([{ timestamp: "2026-12-04T00:00:00Z", close: 101 }]), [
    { timestamp: "2026-12-04T00:00:00Z", price: 101 },
  ]);
});

test("classic terminal source contains no random or hardcoded market fixtures", async () => {
  const moduleSource = await readFile(new URL("../public/liquidity-terminal.js", import.meta.url), "utf8");
  assert.equal(/Math\.random/.test(moduleSource), false);
  assert.equal(/68242|68,242|STRONG BUY|AI AGENTS LIVE/.test(moduleSource), false);

  const pages = await Promise.all([
    readFile(new URL("../public/market-terminal.html", import.meta.url), "utf8"),
    readFile(new URL("../public/terminal.html", import.meta.url), "utf8"),
  ]);
  for (const html of pages) {
    assert.equal(/Math\.random/.test(html), false);
    assert.equal(/68242|68,242|STRONG BUY|AI AGENTS LIVE/.test(html), false);
    assert.match(html, /liquidity-terminal\.js/);
  }
});
