/**
 * Regression tests: agent council research chat — intent parser and
 * deterministic response builders. No LLM anywhere: every answer must be
 * a pure template over verified data, or an explicit no-data reply.
 */
import test from "node:test";
import assert from "node:assert/strict";

const {
  parseCouncilIntent,
  isTradingRelated,
  buildPriceResponse,
  buildBookSummary,
  buildHeatmapSummary,
  buildBacktestSummary,
  buildCouncilSummary,
  buildHelp,
  buildUnknownResponse,
  buildToolsResponse,
  findQuote,
} = await import("../src/lib/council.ts");
const { runBacktest } = await import("../src/lib/backtest.ts");
const { methodsSummary, methodologyLine, METHOD_BY_FAMILY, BACKTEST_DISCIPLINE_SKILL } =
  await import("../src/lib/skillsCatalog.ts");

const SYMBOLS = ["BTCUSD", "ETHUSD", "XAUUSD"];

test("assistant accepts trading research and rejects unrelated conversation", () => {
  assert.equal(isTradingRelated("Explain RSI divergence on BTCUSD"), true);
  assert.equal(isTradingRelated("Compare footprint and order-book liquidity"), true);
  assert.equal(isTradingRelated("What is volatility and ATR?"), true);
  assert.equal(isTradingRelated("Tell me a joke"), false);
  assert.equal(isTradingRelated("What is the capital of France?"), false);
  assert.equal(isTradingRelated(""), false);
});

test("intent parser: price / backtest / book / heatmap / help", () => {
  assert.deepEqual(parseCouncilIntent("what is the price of BTCUSD", SYMBOLS), { kind: "price", symbol: "BTCUSD" });
  assert.deepEqual(parseCouncilIntent("ETHUSD quote please", SYMBOLS), { kind: "price", symbol: "ETHUSD" });
  assert.deepEqual(parseCouncilIntent("backtest worker_007 on BTCUSD", SYMBOLS), { kind: "backtest", symbol: "BTCUSD", agentRef: "worker_007" });
  assert.deepEqual(parseCouncilIntent("show the book for ETHUSD", SYMBOLS), { kind: "book", symbol: "ETHUSD" });
  assert.deepEqual(parseCouncilIntent("what's the spread on btc", []), { kind: "book", symbol: null });
  assert.deepEqual(parseCouncilIntent("heatmap", SYMBOLS), { kind: "heatmap" });
  assert.deepEqual(parseCouncilIntent("top movers today", SYMBOLS), { kind: "heatmap" });
  assert.deepEqual(parseCouncilIntent("help", SYMBOLS), { kind: "help" });
  assert.deepEqual(parseCouncilIntent("what can you do", SYMBOLS), { kind: "help" });
  assert.deepEqual(parseCouncilIntent("", SYMBOLS), { kind: "unknown" });
  // A symbol token alone is a price question.
  assert.deepEqual(parseCouncilIntent("BTCUSD?", SYMBOLS), { kind: "price", symbol: "BTCUSD" });
  // Unknown uppercase symbols never fabricate a known one.
  assert.equal(parseCouncilIntent("what is the price of DOGEFSD", SYMBOLS).symbol, null);
  // Word boundaries: ETHUSD must not match inside other text accidentally.
  assert.deepEqual(parseCouncilIntent("strategy replay for ETHUSD 4h", SYMBOLS), { kind: "backtest", symbol: "ETHUSD", agentRef: null });
});

test("unanswerable questions get an honest unknown intent, never a guess", () => {
  assert.deepEqual(parseCouncilIntent("who is the queen of england", SYMBOLS), { kind: "unknown" });
  const reply = buildUnknownResponse();
  assert.match(reply.text, /no verified data/i);
  assert.match(reply.provenance, /withheld/);
});

function verifiedQuote(overrides = {}) {
  return {
    symbol: "BTCUSD",
    name: "Bitcoin",
    market_group: "crypto",
    currency: "USD",
    last: 45846.97,
    price: 45846.97,
    change_pct: 2.31,
    timestamp: "2026-01-05T11:20:03.000Z",
    event_at: "2026-01-05T11:20:03.000Z",
    retrieved_at: "2026-01-05T11:20:03.000Z",
    status: "LIVE",
    source: "binance-public-spot",
    ...overrides,
  };
}

test("price response is computed from the verified quote only", () => {
  const reply = buildPriceResponse(verifiedQuote(), "BTCUSD");
  assert.match(reply.text, /BTCUSD: last 45,846\.97, \+2\.31% on the day, source binance-public-spot, retrieved 11:20:03 UTC/);
  assert.match(reply.provenance, /verified five-market quote · source binance-public-spot/);

  // DELAYED status is disclosed, not silently relabeled.
  const delayed = buildPriceResponse(verifiedQuote({ status: "DELAYED" }), "BTCUSD");
  assert.match(delayed.text, /\(delayed\)/);

  // Unavailable quote -> honest withholding.
  const none = buildPriceResponse(null, "BTCUSD");
  assert.match(none.text, /no verified quote for BTCUSD/i);
  const unavailable = buildPriceResponse(verifiedQuote({ status: "UNAVAILABLE", last: null }), "BTCUSD");
  assert.match(unavailable.text, /no verified quote/i);
  assert.equal(findQuote([verifiedQuote()], "btcusd").symbol, "BTCUSD");
  assert.equal(findQuote([verifiedQuote()], "MISSING"), null);
});

test("book summary uses real L2 fields and withholds when absent", () => {
  const book = {
    spread: 0.42,
    mid: 43123.21,
    bids: [{ quantity: 12.5 }, { quantity: 2 }],
    asks: [{ quantity: 9.25 }],
    source: "binance-public-l2",
  };
  const reply = buildBookSummary(book, "BTCUSD");
  assert.match(reply.text, /spread 0\.42/);
  assert.match(reply.text, /mid 43,123\.21/);
  assert.match(reply.text, /bid depth 14\.5000 vs ask depth 9\.2500/);
  assert.match(reply.provenance, /public L2 depth · binance-public-l2/);

  const empty = buildBookSummary({ spread: null, mid: null, bids: [], asks: [] }, "BTCUSD");
  assert.match(empty.text, /no verified L2 book/i);
  assert.match(buildBookSummary(null, "BTCUSD").text, /no verified L2 book/i);
});

test("heatmap summary ranks by absolute change and reports breadth", () => {
  const quotes = [
    verifiedQuote(),
    verifiedQuote({ symbol: "XAUUSD", market_group: "commodities", change_pct: -1.1, source: "provider-gold" }),
    verifiedQuote({ symbol: "ETHUSD", change_pct: 0.4, source: "provider-b" }),
  ];
  const reply = buildHeatmapSummary(quotes);
  assert.match(reply.text, /Top movers across 3 verified quotes: BTCUSD \+2\.31%, XAUUSD −1\.10%, ETHUSD \+0\.40%/);
  assert.match(reply.text, /Positive breadth 2 vs negative 1/);
  assert.match(reply.provenance, /3 usable/);
  assert.match(buildHeatmapSummary([]).text, /no verified quotes/i);
});

test("backtest summary carries the hypothetical + cost provenance", () => {
  const bars = [100, 110, 120, 130, 120, 110].map((close, i) => ({
    timestamp: `t${i}`, open: close, high: close, low: close, close, volume: 1,
  }));
  const result = runBacktest(bars, { family: "trend_sma", fast: 1, slow: 2 }, { feeBps: 2, slippageBps: 1 });
  const reply = buildBacktestSummary("BTCUSD", "4h", "trend_sma11_22", result, "worker_001");
  assert.match(reply.text, /worker_001 strategy trend_sma11_22 on BTCUSD 4h replayed 6 bars: return \+18\.0%/);
  assert.match(reply.text, /max DD −7\.7%/);
  assert.match(reply.text, /hypothetical/);
  assert.match(reply.provenance, /backtest · hypothetical · verified bars · fees 2bps\/slippage 1bp · window 6×4h/);
});

test("council summary lists top league members or withholds when the league is empty", () => {
  const reply = buildCouncilSummary(
    [
      { callsign: "worker_007", codename: "Momentum Analyst 007", strategyLabel: "momentum_roc12", returnPct: 6.1 },
      { callsign: "worker_213", codename: "Mean Reversion Analyst 213", strategyLabel: "zscore24_1.75", returnPct: 4.2 },
      { callsign: "worker_101", codename: "Breakout Analyst 101", strategyLabel: "breakout18bar", returnPct: 3.8 },
    ],
    "BTCUSD",
    "4h",
  );
  assert.match(reply.text, /Council of the current top-3 by league/);
  assert.match(reply.text, /worker_007 \(Momentum Analyst 007, momentum_roc12\): \+6\.1%/);
  assert.match(reply.text, /hypothetical backtest replays/);

  const empty = buildCouncilSummary([], "BTCUSD", "4h");
  assert.match(empty.text, /no league results yet/i);
  assert.match(empty.provenance, /withheld/);
});

test("help response documents the supported intents and honesty rule", () => {
  const reply = buildHelp();
  assert.match(reply.text, /price BTCUSD/);
  assert.match(reply.text, /backtest worker_007/);
  assert.match(reply.text, /heatmap/);
  assert.match(reply.text, /book ETHUSD/);
  assert.match(reply.text, /no-data reply/);
  assert.match(reply.provenance, /no LLM/);
});

test("tools intent: deterministic methods answer with honest upstream attribution", () => {
  // With the qlib upstream link provided by the catalog:
  const catalog = {
    available: true,
    count: 5,
    source: "api",
    detail: null,
    skills: [
      { id: "qlib-research", name: "Qlib Research", description: "", path: "", available: true, mode: "research", requiresExternalTools: false, upstream: "https://github.com/microsoft/qlib" },
      { id: "freqtrade-backtest-research", name: "Freqtrade Backtest Research", description: "", path: "", available: true, mode: "research", requiresExternalTools: false, upstream: null },
      { id: "tredye-market-structure-research", name: "Tredye", description: "", path: "", available: true, mode: "research", requiresExternalTools: false, upstream: null },
      { id: "autohedge-market-making-research", name: "AutoHedge", description: "", path: "", available: true, mode: "research", requiresExternalTools: false, upstream: null },
    ],
  };
  const reply = buildToolsResponse(methodsSummary(catalog));
  assert.match(reply.text, /methods: qlib-research \(github\.com\/microsoft\/qlib\) · freqtrade-backtest-research/);
  assert.match(reply.text, /does not run the upstream projects themselves/);
  assert.match(reply.provenance, /skill catalog · derived methodology · research-only/);
  // No upstream link is ever invented for skills that do not provide one.
  assert.ok(!reply.text.includes("freqtrade-backtest-research ("));

  // Catalog unreachable: names from the documented mapping, links withheld.
  const empty = { available: false, count: 0, skills: [], source: "unavailable", detail: "down" };
  const withheld = buildToolsResponse(methodsSummary(empty));
  assert.match(withheld.text, /catalog unreachable/);
  assert.match(withheld.text, /links withheld/);

  // The methodology line for backtest results names the discipline + family method.
  assert.equal(
    methodologyLine("trend_sma", 2),
    "methodology: freqtrade-backtest-research · fees 2bps · no lookahead · walk-forward windowing · family method: qlib-research",
  );
  assert.equal(BACKTEST_DISCIPLINE_SKILL, "freqtrade-backtest-research");
  assert.equal(METHOD_BY_FAMILY.volatility_atr, "autohedge-market-making-research");
  assert.equal(METHOD_BY_FAMILY.breakout_nbar, "tredye-market-structure-research");
  assert.equal(METHOD_BY_FAMILY.mean_reversion_z, "qlib-research");
});

test("intent parser routes tools/skills/questions to the tools intent", () => {
  assert.deepEqual(parseCouncilIntent("what tools do you use", SYMBOLS), { kind: "tools" });
  assert.deepEqual(parseCouncilIntent("which skills does worker_007 use", SYMBOLS), { kind: "tools" });
  assert.deepEqual(parseCouncilIntent("what methodology is behind the backtest", SYMBOLS), { kind: "tools" });
});

test("every builder response carries a non-empty provenance footer", () => {
  const all = [
    buildPriceResponse(verifiedQuote(), "BTCUSD"),
    buildPriceResponse(null, "BTCUSD"),
    buildBookSummary(null, "BTCUSD"),
    buildHeatmapSummary([verifiedQuote()]),
    buildHelp(),
    buildUnknownResponse(),
    buildCouncilSummary([], "BTCUSD", "4h"),
  ];
  for (const reply of all) {
    assert.ok(reply.provenance.length > 0, reply.text);
    assert.ok(reply.text.length > 0);
  }
});
