import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";

import { GET as getLiquidity } from "../src/app/api/liquidity/route.ts";

const originalFetch = globalThis.fetch;
const originalUrl = process.env.MARKET_MIND_API_URL;
const originalToken = process.env.MARKET_MIND_API_TOKEN;

const snapshot = {
  symbol: "BTCUSDT",
  market_group: "crypto",
  status: "live",
  data_note: "Provider observations only",
  sources: {
    depth: "binance_spot_public_partialDepth",
    trades: "binance_spot_public_aggTrade",
    quote: "binance_spot_public_aggTrade",
  },
  quote: { last: 100, status: "live", source: "binance_spot_public_aggTrade" },
  depth: { status: "live", source: "binance_spot_public_partialDepth", bids: [], asks: [] },
  trades: { status: "live", source: "binance_spot_public_aggTrade", summary: { volume: 1 } },
  research: { observations: [], predictions: [], recommendations: [] },
};

describe("3D liquidity proxy", () => {
  beforeEach(() => {
    process.env.MARKET_MIND_API_URL = "https://api.example.test";
    process.env.MARKET_MIND_API_TOKEN = "backend-token";
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    if (originalUrl === undefined) delete process.env.MARKET_MIND_API_URL;
    else process.env.MARKET_MIND_API_URL = originalUrl;
    if (originalToken === undefined) delete process.env.MARKET_MIND_API_TOKEN;
    else process.env.MARKET_MIND_API_TOKEN = originalToken;
  });

  it("returns explicit unavailable state without a backend URL", async () => {
    delete process.env.MARKET_MIND_API_URL;
    const response = await getLiquidity(new Request("http://localhost/api/liquidity"));
    assert.equal(response.status, 503);
    const payload = await response.json();
    assert.equal(payload.status, "unavailable");
  });

  it("rejects invalid symbols and market groups", async () => {
    assert.equal((await getLiquidity(new Request("http://localhost/api/liquidity?symbol=BAD!!"))).status, 400);
    assert.equal((await getLiquidity(new Request("http://localhost/api/liquidity?market_group=unknown"))).status, 400);
  });

  it("forwards the backend token and preserves provider attribution", async () => {
    let calledUrl = "";
    let authorization = "";
    globalThis.fetch = async (input, init) => {
      calledUrl = String(input);
      authorization = new Headers(init?.headers).get("authorization") ?? "";
      return Response.json(snapshot);
    };
    const response = await getLiquidity(
      new Request("http://localhost/api/liquidity?symbol=BTCUSDT&market_group=crypto"),
    );
    assert.equal(response.status, 200);
    assert.match(calledUrl, /\/api\/research\/liquidity\/snapshot\?/);
    assert.match(calledUrl, /symbol=BTCUSDT/);
    assert.equal(authorization, "Bearer backend-token");
    const payload = await response.json();
    assert.equal(payload.sources.depth, "binance_spot_public_partialDepth");
    assert.equal(payload.research.predictions.length, 0);
    assert.equal(JSON.stringify(payload).includes("backend-token"), false);
  });

  it("surfaces upstream failures without invented data", async () => {
    globalThis.fetch = async () => Response.json({ detail: "provider unavailable" }, { status: 503 });
    const response = await getLiquidity(
      new Request("http://localhost/api/liquidity?symbol=BTCUSDT&market_group=crypto"),
    );
    assert.equal(response.status, 503);
    const payload = await response.json();
    assert.equal(payload.status, "unavailable");
    assert.match(payload.detail, /provider unavailable/);
  });
});
