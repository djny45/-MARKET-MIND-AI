/**
 * Regression tests: zero-config data fallbacks.
 *
 * 1. Direct Binance klines parser drops incoherent rows and never invents
 *    candles; /api/direct-bars validates symbol/interval.
 * 2. Skills routes fall back to the deployed Worker catalog (fixed host)
 *    when the FastAPI backend is unconfigured, mapping its shape to the
 *    panel contract.
 * Run with: npm test (Node >= 22.18 type-stripping + ts-resolve hook).
 */
import test from "node:test";
import assert from "node:assert/strict";

const { parseBinanceKlines, CRYPTO_SPECS } = await import("../src/lib/directQuotes.ts");
const directBarsRoute = await import("../src/app/api/direct-bars/route.ts");
const skillsRoute = await import("../src/app/api/skills/route.ts");
const skillDetailRoute = await import("../src/app/api/skills/[skillId]/route.ts");

const NOW = new Date("2026-12-12T08:00:00Z");
const BTC = CRYPTO_SPECS.find((s) => s.display === "BTCUSD");

function kline(openTime, open, high, low, close, volume) {
  return [openTime, String(open), String(high), String(low), String(close), String(volume), openTime + 1];
}

test("parseBinanceKlines keeps coherent rows and drops incoherent ones", () => {
  const bars = parseBinanceKlines(
    [
      kline(1733404800000, 100, 110, 95, 105, 12.5),
      kline(1733408400000, 105, 90, 95, 104, 3), // high < close: incoherent
      kline(1733412000000, 104, 108, 100, "not-a-number", 3),
      "garbage",
    ],
    BTC,
    "4h",
    NOW,
  );
  assert.equal(bars.length, 1);
  assert.equal(bars[0].symbol, "BTCUSD");
  assert.equal(bars[0].close, 105);
  assert.equal(bars[0].source, "binance-public-direct");
  assert.equal(bars[0].status, "historical");
  assert.equal(bars[0].timestamp, new Date(1733404800000).toISOString());
});

test("direct-bars route rejects unsupported symbol and interval", async () => {
  const badSymbol = await directBarsRoute.GET(new Request("http://terminal.test/api/direct-bars?symbols=DOGEUSD&interval=4h"));
  assert.equal(badSymbol.status, 400);
  const badInterval = await directBarsRoute.GET(new Request("http://terminal.test/api/direct-bars?symbols=BTCUSD&interval=2m"));
  assert.equal(badInterval.status, 400);
});

test("direct-bars route returns provider bars when upstream responds", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () => Response.json([kline(1733404800000, 100, 110, 95, 105, 7)]);
  try {
    const res = await directBarsRoute.GET(new Request("http://terminal.test/api/direct-bars?symbols=BTCUSD&interval=4h"));
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.equal(body.available, true);
    assert.equal(body.bars[0].source, "binance-public-direct");
  } finally {
    globalThis.fetch = original;
  }
});

test("skills route falls back to the Worker catalog when backend is unconfigured", async () => {
  const saved = process.env.MARKET_MIND_API_URL;
  delete process.env.MARKET_MIND_API_URL;
  const original = globalThis.fetch;
  const seen = [];
  globalThis.fetch = async (url) => {
    seen.push(String(url));
    return Response.json({
      status: "available",
      count: 1,
      skills: [{
        id: "mm-skill-001",
        name: "Provider Adapter Design",
        description: "Research skill: Provider Adapter Design.",
        mode: "research_evaluation_only",
        requires_external_tools: 0,
        available: 1,
      }],
      execution: { paper_trading: false, broker_execution: false, real_money: false },
    });
  };
  try {
    const res = await skillsRoute.GET();
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.equal(body.source, "cloudflare-worker-catalog");
    assert.equal(body.count, 1);
    assert.equal(body.skills[0].id, "mm-skill-001");
    assert.equal(body.skills[0].available, true);
    assert.equal(body.skills[0].path, "");
    assert.ok(seen[0].startsWith("https://market-mind-research-api.market-mind-research.workers.dev/api/skills"));
  } finally {
    globalThis.fetch = original;
    if (saved !== undefined) process.env.MARKET_MIND_API_URL = saved;
  }
});

test("skill detail route falls back to the Worker catalog", async () => {
  const saved = process.env.MARKET_MIND_API_URL;
  delete process.env.MARKET_MIND_API_URL;
  const original = globalThis.fetch;
  globalThis.fetch = async () => Response.json({
    id: "mm-skill-001",
    content: "### 001. Provider Adapter Design",
    description: "Research skill.",
    mode: "research_evaluation_only",
    broker_execution: false,
  });
  try {
    const res = await skillDetailRoute.GET(new Request("http://terminal.test"), {
      params: Promise.resolve({ skillId: "mm-skill-001" }),
    });
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.equal(body.id, "mm-skill-001");
    assert.match(body.content, /Provider Adapter/);
  } finally {
    globalThis.fetch = original;
    if (saved !== undefined) process.env.MARKET_MIND_API_URL = saved;
  }
});
