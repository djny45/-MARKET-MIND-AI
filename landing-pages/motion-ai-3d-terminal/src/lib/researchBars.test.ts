import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ingestResearchBars, parseSymbols, readResearchBars } from "./researchBars";

const validBar = {
  timestamp: "2026-12-04T08:00:00.000Z",
  open: 100,
  high: 110,
  low: 95,
  close: 105,
  volume: 1234,
  source: "binance-public",
  status: "historical",
  retrieved_at: "2026-12-04T08:05:00.000Z",
};

function workerResponse(symbol: string, bars: unknown[] = [validBar], extras: Record<string, unknown> = {}) {
  return Response.json({
    symbol,
    interval: "4h",
    available: bars.length > 0,
    count: bars.length,
    bars,
    source: bars.length ? "binance-public" : null,
    status: bars.length ? "historical" : "unavailable",
    retrieved_at: bars.length ? validBar.retrieved_at : null,
    ...extras,
  });
}

describe("Cloudflare D1 research bars contract", () => {
  const previousEnv = {
    url: process.env.MARKET_MIND_HISTORY_API_URL,
    token: process.env.MARKET_MIND_API_TOKEN,
  };

  beforeEach(() => {
    process.env.MARKET_MIND_HISTORY_API_URL = "https://market-mind-research-api.market-mind-research.workers.dev";
    process.env.MARKET_MIND_API_TOKEN = "test-worker-token";
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    if (previousEnv.url === undefined) delete process.env.MARKET_MIND_HISTORY_API_URL;
    else process.env.MARKET_MIND_HISTORY_API_URL = previousEnv.url;
    if (previousEnv.token === undefined) delete process.env.MARKET_MIND_API_TOKEN;
    else process.env.MARKET_MIND_API_TOKEN = previousEnv.token;
  });

  it("normalizes, deduplicates and bounds symbols", () => {
    expect(parseSymbols(" btcusd,ETHUSD,btcusd, bad space, SOLUSD ")).toEqual(["BTCUSD", "ETHUSD", "SOLUSD"]);
  });

  it("reads the Worker D1 GET route with bearer authentication and never POSTs on read", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      expect(String(input)).toContain("/api/terminal/research-bars?symbol=BTCUSD&interval=4h&limit=500");
      expect(init?.method).toBe("GET");
      expect(new Headers(init?.headers).get("authorization")).toBe("Bearer test-worker-token");
      return workerResponse("BTCUSD");
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await readResearchBars(["BTCUSD"], "4h");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.available).toBe(true);
    expect(result.dataOrigin).toBe("cloudflare-d1-historical-research");
    expect(result.bars[0]).toMatchObject({
      symbol: "BTCUSD",
      source: "binance-public",
      status: "historical",
      retrievedAt: validBar.retrieved_at,
    });
  });

  it("represents a successful empty D1 read as empty data, not an upstream error", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => workerResponse("BTCUSD", [])));

    const result = await readResearchBars(["BTCUSD"], "4h");
    expect(result.enabled).toBe(true);
    expect(result.available).toBe(false);
    expect(result.bars).toEqual([]);
    expect(result.detail).toMatch(/No historical OHLCV rows are stored/);
  });

  it("preserves an explicit ingestion POST as POST", async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      expect(init?.method).toBe("POST");
      return workerResponse("BTCUSD");
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await ingestResearchBars(["BTCUSD"], "4h");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.available).toBe(true);
  });

  it("rejects mismatched response symbol or interval", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => workerResponse("ETHUSD")));
    const result = await readResearchBars(["BTCUSD"], "4h");
    expect(result.available).toBe(false);
    expect(result.detail).toMatch(/identity did not match/);
  });

  it("rejects bars with wrong provenance, invalid OHLC, or missing retrieval time", async () => {
    const invalid = [
      { ...validBar, status: "live" },
      { ...validBar, high: 90 },
      { ...validBar, retrieved_at: undefined },
    ];
    vi.stubGlobal("fetch", vi.fn(async () => workerResponse("BTCUSD", invalid)));
    const result = await readResearchBars(["BTCUSD"], "4h");
    expect(result.available).toBe(false);
    expect(result.bars).toEqual([]);
  });

  it("does not call Worker when auth configuration is absent", async () => {
    delete process.env.MARKET_MIND_API_TOKEN;
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const result = await readResearchBars(["BTCUSD"], "4h");
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.detail).toMatch(/MARKET_MIND_API_TOKEN is not configured/);
  });

  it("blocks an unapproved Worker hostname", async () => {
    process.env.MARKET_MIND_HISTORY_API_URL = "https://other-account.workers.dev";
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const result = await readResearchBars(["BTCUSD"], "4h");
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.detail).toMatch(/approved Cloudflare research Worker/);
  });
});
