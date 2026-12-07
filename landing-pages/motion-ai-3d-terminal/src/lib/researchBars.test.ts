import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { ingestResearchBars, parseSymbols, readResearchBars } from "./researchBars.ts";
import { POST as postResearchBars } from "../app/api/research-bars/route.ts";

const validBar = {
  timestamp: "2026-12-04T08:00:00.000Z",
  open: 100, high: 110, low: 95, close: 105, volume: 1234,
  source: "binance-public", status: "historical",
  retrieved_at: "2026-12-04T08:05:00.000Z",
};

function workerResponse(symbol: string, bars: unknown[] = [validBar]) {
  return Response.json({
    symbol, interval: "4h", available: bars.length > 0, count: bars.length, bars,
    source: bars.length ? "binance-public" : null,
    status: bars.length ? "historical" : "unavailable",
    retrieved_at: bars.length ? validBar.retrieved_at : null,
  });
}

describe("Cloudflare D1 historical bars contract", () => {
  const originalFetch = globalThis.fetch;
  const originalUrl = process.env.MARKET_MIND_HISTORY_API_URL;
  const originalToken = process.env.MARKET_MIND_API_TOKEN;
  const originalIngestToken = process.env.MARKET_MIND_INGEST_TOKEN;

  beforeEach(() => {
    process.env.MARKET_MIND_HISTORY_API_URL = "https://market-mind-research-api.market-mind-research.workers.dev";
    process.env.MARKET_MIND_API_TOKEN = "unit-test-token";
    process.env.MARKET_MIND_INGEST_TOKEN = "operator-secret";
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    if (originalUrl === undefined) delete process.env.MARKET_MIND_HISTORY_API_URL;
    else process.env.MARKET_MIND_HISTORY_API_URL = originalUrl;
    if (originalToken === undefined) delete process.env.MARKET_MIND_API_TOKEN;
    else process.env.MARKET_MIND_API_TOKEN = originalToken;
    if (originalIngestToken === undefined) delete process.env.MARKET_MIND_INGEST_TOKEN;
    else process.env.MARKET_MIND_INGEST_TOKEN = originalIngestToken;
  });

  it("normalizes and deduplicates requested symbols", () => {
    assert.deepEqual(parseSymbols(" btcusd,ETHUSD,btcusd, bad space,SOLUSD "), ["BTCUSD", "ETHUSD", "SOLUSD"]);
  });

  it("reads the D1 endpoint with GET and bearer auth", async () => {
    let calls = 0;
    globalThis.fetch = async (input, init) => {
      calls++;
      assert.match(String(input), /\/api\/terminal\/research-bars\?symbol=BTCUSD&interval=4h&limit=500/);
      assert.equal(init?.method, "GET");
      assert.equal(new Headers(init?.headers).get("authorization"), "Bearer unit-test-token");
      return workerResponse("BTCUSD");
    };
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(calls, 1);
    assert.equal(result.available, true);
    assert.equal(result.dataOrigin, "cloudflare-d1-historical-research");
    assert.equal(result.bars[0]?.status, "historical");
    assert.equal(result.bars[0]?.source, "binance-public");
    assert.equal(result.bars[0]?.retrievedAt, validBar.retrieved_at);
  });

  it("treats an empty D1 response as a successful empty read", async () => {
    globalThis.fetch = async () => workerResponse("BTCUSD", []);
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(result.enabled, true);
    assert.equal(result.available, false);
    assert.deepEqual(result.bars, []);
    assert.match(result.detail, /No historical OHLCV rows are stored/);
  });

  it("keeps ingestion as an explicit POST operation", async () => {
    globalThis.fetch = async (_input, init) => {
      assert.equal(init?.method, "POST");
      return workerResponse("BTCUSD");
    };
    const result = await ingestResearchBars(["BTCUSD"], "4h");
    assert.equal(result.available, true);
  });

  it("rejects a response for the wrong symbol", async () => {
    globalThis.fetch = async () => workerResponse("ETHUSD");
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(result.available, false);
    assert.match(result.detail, /identity did not match/);
  });

  it("rejects bars with non-historical status, invalid OHLC, or no retrieval timestamp", async () => {
    globalThis.fetch = async () => workerResponse("BTCUSD", [
      { ...validBar, status: "live" },
      { ...validBar, high: 90 },
      { ...validBar, retrieved_at: undefined },
    ]);
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(result.available, false);
    assert.deepEqual(result.bars, []);
  });

  it("fails closed without a configured worker token", async () => {
    delete process.env.MARKET_MIND_API_TOKEN;
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(calls, 0);
    assert.match(result.detail, /MARKET_MIND_API_TOKEN is not configured/);
  });

  it("blocks unapproved Worker hosts", async () => {
    process.env.MARKET_MIND_HISTORY_API_URL = "https://other-account.workers.dev";
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(calls, 0);
    assert.match(result.detail, /approved Cloudflare research Worker/);
  });

  it("rejects the ingestion route without the operator token", async () => {
    delete process.env.MARKET_MIND_INGEST_TOKEN;
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const response = await postResearchBars(
      new Request("http://localhost/api/research-bars?symbols=BTCUSD&interval=4h"),
    );
    assert.equal(response.status, 401);
    assert.equal(calls, 0);
  });

  it("rejects an incorrect operator ingest token", async () => {
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const response = await postResearchBars(
      new Request("http://localhost/api/research-bars?symbols=BTCUSD&interval=4h", {
        headers: { "x-market-mind-ingest-token": "wrong-secret" },
      }),
    );
    assert.equal(response.status, 401);
    assert.equal(calls, 0);
  });

  it("authorizes ingestion with the operator token and forwards the worker bearer token", async () => {
    let method: string | null = null;
    let authorization: string | null = null;
    globalThis.fetch = async (_input, init) => {
      method = init?.method ?? null;
      authorization = new Headers(init?.headers).get("authorization");
      return workerResponse("BTCUSD");
    };
    const response = await postResearchBars(
      new Request("http://localhost/api/research-bars?symbols=BTCUSD&interval=4h", {
        headers: { "x-market-mind-ingest-token": "operator-secret" },
      }),
    );
    assert.equal(response.status, 200);
    assert.equal(method, "POST");
    assert.equal(authorization, "Bearer unit-test-token");
    const payload = await response.json();
    assert.equal(payload.available, true);
    assert.equal(payload.dataOrigin, "cloudflare-d1-historical-research");
  });
});
