import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { POST as postMarketStructure } from "../app/api/research/market-structure/route.ts";
import {
  ALLOWED_INTERVALS,
  MAX_ROWS_PER_SYMBOL,
  ingestResearchBars,
  parseSymbols,
  readResearchBars,
} from "./researchBars.ts";
import { GET as getResearchBars, POST as postResearchBars } from "../app/api/research-bars/route.ts";

const validBar = {
  timestamp: "2026-12-04T08:00:00.000Z",
  open: 100, high: 110, low: 95, close: 105, volume: 1234,
  source: "binance-public", status: "historical",
  retrieved_at: "2026-12-04T08:05:00.000Z",
};

function workerResponse(symbol: string, bars: unknown[] = [validBar], interval = "4h") {
  return Response.json({
    symbol, interval, available: bars.length > 0, count: bars.length, bars,
    source: bars.length ? "binance-public" : null,
    status: bars.length ? "historical" : "unavailable",
    retrieved_at: bars.length ? validBar.retrieved_at : null,
  });
}

function ingestionRequest(body: unknown, token = "operator-secret") {
  return new Request("http://localhost/api/research-bars?symbols=BTCUSD&interval=4h", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-market-mind-ingest-token": token,
    },
    body: JSON.stringify(body),
  });
}

function rows(count: number) {
  const eventMs = Date.parse(validBar.timestamp);
  const retrievalMs = Date.parse(validBar.retrieved_at);
  return Array.from({ length: count }, (_, index) => ({
    ...validBar,
    timestamp: new Date(eventMs + index * 60_000).toISOString(),
    retrieved_at: new Date(retrievalMs + index * 60_000).toISOString(),
  }));
}

describe("Cloudflare D1 historical bars contract", () => {
  const originalFetch = globalThis.fetch;
  const originalUrl = process.env.MARKET_MIND_HISTORY_API_URL;
  const originalHistoryToken = process.env.MARKET_MIND_HISTORY_API_TOKEN;
  const originalApiToken = process.env.MARKET_MIND_API_TOKEN;
  const originalIngestToken = process.env.MARKET_MIND_INGEST_TOKEN;
  const originalApiUrl = process.env.MARKET_MIND_API_URL;

  beforeEach(() => {
    process.env.MARKET_MIND_HISTORY_API_URL = "https://market-mind-research-api.market-mind-research.workers.dev";
    process.env.MARKET_MIND_HISTORY_API_TOKEN = "worker-secret";
    process.env.MARKET_MIND_API_TOKEN = "fastapi-token";
    process.env.MARKET_MIND_INGEST_TOKEN = "operator-secret";
    process.env.MARKET_MIND_API_URL = "https://api.example.test";
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    const restore = (key: string, value: string | undefined) => {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    };
    restore("MARKET_MIND_HISTORY_API_URL", originalUrl);
    restore("MARKET_MIND_HISTORY_API_TOKEN", originalHistoryToken);
    restore("MARKET_MIND_API_TOKEN", originalApiToken);
    restore("MARKET_MIND_INGEST_TOKEN", originalIngestToken);
    restore("MARKET_MIND_API_URL", originalApiUrl);
  });

  it("normalizes and deduplicates requested symbols, including slash pairs", () => {
    assert.deepEqual(
      parseSymbols(" btcusd,EUR/USD,btcusd, bad space,SOLUSD "),
      ["BTCUSD", "EUR/USD", "SOLUSD"],
    );
  });

  it("returns explicit unavailable state when the history service URL is missing", async () => {
    delete process.env.MARKET_MIND_HISTORY_API_URL;
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const response = await getResearchBars(
      new Request("http://localhost/api/research-bars?symbols=BTCUSD&interval=4h"),
    );
    const payload = await response.json();
    assert.equal(response.status, 200);
    assert.equal(calls, 0);
    assert.equal(payload.available, false);
    assert.equal(payload.enabled, false);
    assert.deepEqual(payload.bars, []);
    assert.equal(payload.dataOrigin, "cloudflare-d1-historical-research");
    assert.match(payload.detail, /MARKET_MIND_HISTORY_API_URL is not configured/);
  });

  it("rejects a stale backend origin instead of falling back to it", async () => {
    process.env.MARKET_MIND_HISTORY_API_URL = "https://api.example.test";
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(calls, 0);
    assert.equal(result.available, false);
    assert.deepEqual(result.bars, []);
    assert.match(result.detail, /approved Cloudflare research Worker/);
  });

  it("fails closed on Worker authentication rejection", async () => {
    globalThis.fetch = async () => Response.json(
      { detail: "Unauthorized", bars: [] },
      { status: 401 },
    );
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(result.available, false);
    assert.equal(result.upstreamFailure, true);
    assert.deepEqual(result.bars, []);
    assert.match(result.detail, /Unauthorized/);
  });

  it("reads slash-form symbols from the D1 endpoint", async () => {
    let symbol: string | null = null;
    globalThis.fetch = async (input) => {
      symbol = new URL(String(input)).searchParams.get("symbol");
      return workerResponse("EUR/USD");
    };
    const result = await readResearchBars(["EUR/USD"], "4h");
    assert.equal(symbol, "EUR/USD");
    assert.equal(result.available, true);
    assert.equal(result.bars[0]?.symbol, "EUR/USD");
  });

  it("reads the D1 endpoint with GET and the dedicated Worker bearer token", async () => {
    let calls = 0;
    globalThis.fetch = async (input, init) => {
      calls++;
      assert.match(String(input), /\/api\/terminal\/research-bars\?symbol=BTCUSD&interval=4h&limit=500/);
      assert.equal(init?.method, "GET");
      assert.equal(new Headers(init?.headers).get("authorization"), "Bearer worker-secret");
      assert.notEqual(new Headers(init?.headers).get("authorization"), "Bearer fastapi-token");
      return workerResponse("BTCUSD");
    };
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(calls, 1);
    assert.equal(result.available, true);
    assert.equal(result.dataOrigin, "cloudflare-d1-historical-research");
    assert.equal(result.bars[0]?.status, "historical");
    assert.equal(result.bars[0]?.source, "binance-public");
    assert.equal(result.bars[0]?.retrievedAt, validBar.retrieved_at);
    assert.equal(result.upstreamFailure, false);
  });

  it("supports every permitted historical interval", async () => {
    for (const interval of ALLOWED_INTERVALS) {
      globalThis.fetch = async (input, init) => {
        assert.equal(init?.method, "GET");
        assert.equal(new URL(String(input)).searchParams.get("interval"), interval);
        return workerResponse("BTCUSD", [validBar], interval);
      };
      const result = await readResearchBars(["BTCUSD"], interval);
      assert.equal(result.available, true, `interval ${interval}`);
      assert.equal(result.bars[0]?.interval, interval);
    }
  });

  it("caps Worker rows at 500 per symbol", async () => {
    globalThis.fetch = async () => workerResponse("BTCUSD", rows(MAX_ROWS_PER_SYMBOL + 100));
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(result.bars.length, MAX_ROWS_PER_SYMBOL);
    assert.equal(result.available, true);
  });

  it("treats an empty D1 response as a successful empty read", async () => {
    globalThis.fetch = async () => workerResponse("BTCUSD", []);
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(result.enabled, true);
    assert.equal(result.available, false);
    assert.deepEqual(result.bars, []);
    assert.equal(result.upstreamFailure, false);
    assert.match(result.detail, /No historical OHLCV rows are stored/);
  });

  it("keeps ingestion as an explicit POST operation", async () => {
    let requestBody = "";
    globalThis.fetch = async (_input, init) => {
      assert.equal(init?.method, "POST");
      requestBody = String(init?.body ?? "");
      return workerResponse("BTCUSD");
    };
    const result = await ingestResearchBars(["BTCUSD"], "4h", [validBar]);
    assert.equal(result.available, true);
    assert.match(requestBody, /"bars"/);
    assert.match(requestBody, /binance-public/);
  });

  it("refuses ingestion without a bars payload", async () => {
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const result = await ingestResearchBars(["BTCUSD"], "4h");
    assert.equal(calls, 0);
    assert.equal(result.available, false);
    assert.match(result.detail, /requires a bars array/);
  });

  it("refuses multi-symbol ingestion instead of duplicating bars", async () => {
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const result = await ingestResearchBars(["BTCUSD", "ETHUSD"], "4h", [validBar]);
    assert.equal(calls, 0);
    assert.equal(result.available, false);
    assert.match(result.detail, /exactly one symbol/);
  });

  it("rejects a response for the wrong symbol", async () => {
    globalThis.fetch = async () => workerResponse("ETHUSD");
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(result.available, false);
    assert.equal(result.upstreamFailure, true);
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
    assert.equal(result.upstreamFailure, false);
  });

  it("keeps valid candles when mixed with malformed Worker array elements", async () => {
    globalThis.fetch = async () => workerResponse("BTCUSD", [
      null,
      "not-a-bar",
      42,
      {},
      { ...validBar, status: "live" },
      { ...validBar, high: 90 },
      validBar,
    ]);
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(result.available, true);
    assert.equal(result.bars.length, 1);
    assert.equal(result.bars[0]?.source, "binance-public");
    assert.equal(result.bars[0]?.status, "historical");
    assert.equal(result.bars[0]?.retrievedAt, validBar.retrieved_at);
    assert.equal(result.upstreamFailure, false);
  });

  it("fails closed without a configured Worker bearer token", async () => {
    delete process.env.MARKET_MIND_HISTORY_API_TOKEN;
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(calls, 0);
    assert.match(result.detail, /MARKET_MIND_HISTORY_API_TOKEN is not configured/);
  });

  it("does not use the FastAPI bearer token for the Worker", async () => {
    delete process.env.MARKET_MIND_HISTORY_API_TOKEN;
    process.env.MARKET_MIND_API_TOKEN = "fastapi-token";
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(calls, 0);
    assert.match(result.detail, /MARKET_MIND_HISTORY_API_TOKEN is not configured/);
  });

  it("keeps the HTTP status when an upstream error body is not JSON", async () => {
    globalThis.fetch = async () => new Response("upstream unavailable", { status: 503 });
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(result.available, false);
    assert.equal(result.upstreamFailure, true);
    assert.match(result.detail, /BTCUSD: Historical Worker returned HTTP 503/);
  });

  it("keeps the FastAPI bearer token for the market-structure proxy", async () => {
    let authorization: string | null = null;
    globalThis.fetch = async (_input, init) => {
      authorization = new Headers(init?.headers).get("authorization");
      return Response.json({ research_only: true, broker_execution: false });
    };
    const response = await postMarketStructure(new Request(
      "http://localhost/api/research/market-structure",
      {
        method: "POST",
        body: JSON.stringify({ high: [10, 11, 12], low: [9, 10, 11], close: [9.5, 10.5, 11.5] }),
      },
    ));
    assert.equal(response.status, 200);
    assert.equal(authorization, "Bearer fastapi-token");
  });

  it("blocks unapproved Worker hosts", async () => {
    process.env.MARKET_MIND_HISTORY_API_URL = "https://other-account.workers.dev";
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(calls, 0);
    assert.match(result.detail, /approved Cloudflare research Worker/);
  });

  it("reports symbol-specific Worker timeouts", async () => {
    let calls = 0;
    globalThis.fetch = async () => {
      calls++;
      const error = new Error("aborted");
      error.name = "AbortError";
      throw error;
    };
    const result = await readResearchBars(["BTCUSD"], "4h");
    assert.equal(calls, 1);
    assert.equal(result.available, false);
    assert.equal(result.upstreamFailure, true);
    assert.match(result.detail, /BTCUSD: Historical Worker request timed out/);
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

  it("rejects an equal-length incorrect operator ingest token", async () => {
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const response = await postResearchBars(
      new Request("http://localhost/api/research-bars?symbols=BTCUSD&interval=4h", {
        headers: { "x-market-mind-ingest-token": "operator-secreT" },
      }),
    );
    assert.equal(response.status, 401);
    assert.equal(calls, 0);
  });

  it("authorizes ingestion with the operator token and forwards only the Worker bearer token", async () => {
    let method: string | null = null;
    let authorization: string | null = null;
    globalThis.fetch = async (_input, init) => {
      method = init?.method ?? null;
      authorization = new Headers(init?.headers).get("authorization");
      return workerResponse("BTCUSD");
    };
    const response = await postResearchBars(
      ingestionRequest({ bars: [validBar] }),
    );
    assert.equal(response.status, 200);
    assert.equal(method, "POST");
    assert.equal(authorization, "Bearer worker-secret");
    assert.notEqual(authorization, "Bearer fastapi-token");
    const payload = await response.json();
    assert.equal(payload.available, true);
    assert.equal(payload.dataOrigin, "cloudflare-d1-historical-research");
  });

  it("rejects an authorized ingestion request without a bars payload", async () => {
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const response = await postResearchBars(
      ingestionRequest({}),
    );
    assert.equal(response.status, 400);
    assert.equal(calls, 0);
    const payload = await response.json();
    assert.match(payload.detail, /bars array/);
  });

  it("rejects ingestion without exactly one symbol", async () => {
    let calls = 0;
    globalThis.fetch = async () => { calls++; return workerResponse("BTCUSD"); };
    const response = await postResearchBars(
      new Request("http://localhost/api/research-bars?interval=4h", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-market-mind-ingest-token": "operator-secret",
        },
        body: JSON.stringify({ bars: [validBar] }),
      }),
    );
    assert.equal(response.status, 400);
    assert.equal(calls, 0);
    const payload = await response.json();
    assert.match(payload.detail, /exactly one symbols query value/);
  });

  it("returns 200 for a successful empty ingestion", async () => {
    let method: string | null = null;
    globalThis.fetch = async (_input, init) => {
      method = init?.method ?? null;
      return workerResponse("BTCUSD", []);
    };
    const response = await postResearchBars(
      ingestionRequest({ bars: [] }),
    );
    assert.equal(response.status, 200);
    assert.equal(method, "POST");
    const payload = await response.json();
    assert.equal(payload.available, false);
    assert.equal(payload.upstreamFailure, false);
    assert.match(payload.detail, /No historical OHLCV rows are stored/);
  });

  it("returns 502 only for genuine Worker failures", async () => {
    globalThis.fetch = async () => Response.json({ detail: "Worker unavailable" }, { status: 503 });
    const response = await postResearchBars(
      ingestionRequest({ bars: [validBar] }),
    );
    assert.equal(response.status, 502);
    const payload = await response.json();
    assert.equal(payload.upstreamFailure, true);
    assert.match(payload.detail, /Worker unavailable/);
  });

  it("keeps GET read-only and never triggers ingestion", async () => {
    let method: string | null = null;
    globalThis.fetch = async (_input, init) => {
      method = init?.method ?? null;
      return workerResponse("BTCUSD");
    };
    const response = await getResearchBars(
      new Request("http://localhost/api/research-bars?symbols=BTCUSD&interval=4h"),
    );
    assert.equal(response.status, 200);
    assert.equal(method, "GET");
    const payload = await response.json();
    assert.equal(payload.available, true);
  });
});
