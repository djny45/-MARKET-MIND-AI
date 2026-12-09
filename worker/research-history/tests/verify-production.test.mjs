import { describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  APPROVED_WORKER_HOST,
  FIXTURE,
  VerificationError,
  readConfig,
  runVerification,
  validateBar,
  validatePayload,
  verifyWrite,
} from "../scripts/verify-production.mjs";

const ENV = {
  MARKET_MIND_HISTORY_API_URL: `https://${APPROVED_WORKER_HOST}`,
  MARKET_MIND_HISTORY_API_TOKEN: "worker-secret",
  MARKET_MIND_INGEST_TOKEN: "ingest-secret",
  MARKET_MIND_TERMINAL_URL: "https://terminal.example.test",
};

function bar(overrides = {}) {
  return {
    timestamp: "2026-01-02T00:00:00.000Z",
    retrieved_at: "2026-01-02T00:05:00.000Z",
    open: 100, high: 110, low: 95, close: 105, volume: 1234,
    source: "binance-public",
    status: "historical",
    ...overrides,
  };
}

function payload(overrides = {}) {
  const bars = overrides.bars ?? [bar()];
  return {
    symbol: "BTCUSD",
    interval: "4h",
    available: bars.length > 0,
    count: bars.length,
    bars,
    source: bars.length ? [...new Set(bars.map((item) => item.source))].join(",") : null,
    status: bars.length ? "historical" : "unavailable",
    retrieved_at: bars.length ? bars[bars.length - 1].retrieved_at : null,
    ...overrides,
  };
}

function response(body, status = 200) {
  return { status, text: async () => JSON.stringify(body) };
}

describe("production verifier configuration", () => {
  it("refuses to run without a Worker URL or token", () => {
    assert.throws(() => readConfig({}), (error) => error.exitCode === 2);
    assert.throws(
      () => readConfig({ MARKET_MIND_HISTORY_API_URL: `https://${APPROVED_WORKER_HOST}` }),
      (error) => error.exitCode === 2,
    );
  });

  it("refuses non-HTTPS and unapproved hosts", () => {
    for (const url of [
      `http://${APPROVED_WORKER_HOST}`,
      "https://other-account.workers.dev",
      "https://user:pass@market-mind-research-api.market-mind-research.workers.dev",
      "https://market-mind-research-api.market-mind-research.workers.dev?x=1",
    ]) {
      assert.throws(
        () => readConfig({ ...ENV, MARKET_MIND_HISTORY_API_URL: url }),
        (error) => error.exitCode === 3,
        url,
      );
    }
  });

  it("accepts the approved Worker and terminal targets", () => {
    assert.equal(readConfig(ENV).target, "worker");
    const terminal = readConfig(ENV, "terminal");
    assert.equal(terminal.target, "terminal");
    assert.equal(terminal.base, "https://terminal.example.test");
  });
});

describe("provenance validation", () => {
  it("accepts a canonical historical bar", () => {
    assert.equal(validateBar(bar()), null);
  });

  it("rejects non-canonical, reversed, non-finite and non-historical bars", () => {
    assert.match(validateBar(bar({ timestamp: "2026-01-02T02:00:00+02:00" })), /canonical/);
    assert.match(validateBar(bar({ retrieved_at: "2026-01-01T00:00:00.000Z" })), /precedes/);
    assert.match(validateBar(bar({ open: Number.POSITIVE_INFINITY })), /finite/);
    assert.match(validateBar(bar({ high: 90 })), /high/);
    assert.match(validateBar(bar({ status: "live" })), /historical/);
    assert.match(validateBar(bar({ source: "  " })), /source/);
  });

  it("rejects duplicate timestamps, bad ordering and identity mismatches", () => {
    const duplicate = payload({ bars: [bar(), bar()] });
    duplicate.source = "binance-public";
    assert.match(validatePayload(duplicate, { symbol: "BTCUSD", interval: "4h" }).join(";"), /duplicate/);

    const multiProvider = payload({
      bars: [bar(), bar({ source: "approved-provider" })],
    });
    multiProvider.source = "mixed";
    assert.deepEqual(validatePayload(multiProvider, { symbol: "BTCUSD", interval: "4h" }), []);

    const descending = payload({
      bars: [
        bar({ timestamp: "2026-01-02T04:00:00.000Z", retrieved_at: "2026-01-02T04:05:00.000Z" }),
        bar(),
      ],
    });
    descending.source = "binance-public";
    assert.match(validatePayload(descending, { symbol: "BTCUSD", interval: "4h" }).join(";"), /sorted/);

    assert.match(
      validatePayload(payload(), { symbol: "ETHUSD", interval: "4h" }).join(";"),
      /symbol identity/,
    );
  });

  it("rejects inconsistent count, status and source", () => {
    const bad = payload();
    bad.count = 9;
    bad.status = "live";
    bad.source = "nope";
    const errors = validatePayload(bad, { symbol: "BTCUSD", interval: "4h" }).join(";");
    assert.match(errors, /count/);
    assert.match(errors, /status/);
    assert.match(errors, /source/);
  });
});

describe("production verification flows", () => {
  it("fails when unauthenticated GET is not rejected", async () => {
    const fetchImpl = async () => response({ bars: [] }, 200);
    await assert.rejects(
      runVerification({ env: ENV, argv: [], fetchImpl }),
      (error) => error.exitCode === 1 && /unauthenticated/.test(error.message),
    );
  });

  it("passes a read-only Worker verification", async () => {
    const calls = [];
    const fetchImpl = async (url, init) => {
      calls.push({ url: String(url), init });
      if (!init?.method) return response({ detail: "Unauthorized" }, 401);
      return response(payload({ symbol: "BTCUSD" }));
    };
    const result = await runVerification({ env: ENV, argv: ["--symbol=BTCUSD"], fetchImpl });
    assert.equal(result.unauthenticated.rejected, true);
    assert.equal(result.read_only.count, 1);
    assert.deepEqual(result.read_only.sources, ["binance-public"]);
    assert.equal(calls.length, 2);
    assert.equal(calls[0].url.includes("BTCUSD"), true);
    assert.equal(new Headers(calls[1].init.headers).get("authorization"), "Bearer worker-secret");
    assert.equal(JSON.stringify(result).includes("worker-secret"), false);
  });

  it("reads a terminal route without leaking the Worker token", async () => {
    const calls = [];
    const fetchImpl = async (url, init) => {
      calls.push({ url: String(url), init });
      return response(payload({ symbol: "BTCUSD" }));
    };
    const result = await runVerification({
      env: ENV, argv: ["--target=terminal", "--symbol=BTCUSD"], fetchImpl,
    });
    assert.equal(result.target, "terminal");
    assert.equal(calls.length, 1);
    assert.match(calls[0].url, /^https:\/\/terminal\.example\.test\/api\/research-bars\?/);
    assert.match(calls[0].url, /symbols=BTCUSD/);
    assert.equal(new Headers(calls[0].init?.headers).get("authorization") ?? "", "");
  });

  it("requires the ingest token for a terminal write", async () => {
    const env = { ...ENV, MARKET_MIND_INGEST_TOKEN: "" };
    const fetchImpl = async () => response(payload({ symbol: FIXTURE.symbol }));
    await assert.rejects(
      runVerification({ env, argv: ["--target=terminal", "--write"], fetchImpl }),
      (error) => error.exitCode === 2 && /INGEST_TOKEN/.test(error.message),
    );
  });

  it("verifies fixture write, read-back and non-duplicating upsert", async () => {
    const state = new Map();
    const fetchImpl = async (url, init) => {
      const method = init?.method ?? "GET";
      const parsed = new URL(String(url));
      const symbol = parsed.searchParams.get("symbol")
        ?? parsed.searchParams.get("symbols");
      const key = `${symbol}:${(parsed.searchParams.get("interval") ?? "4h")}`;
      if (method === "POST") {
        const body = JSON.parse(init.body);
        const current = state.get(key) ?? [];
        for (const candidate of body.bars) {
          const index = current.findIndex((item) => item.timestamp === candidate.timestamp);
          if (index >= 0) current[index] = candidate;
          else current.push(candidate);
        }
        state.set(key, current);
        return response(payload({ symbol, bars: current }));
      }
      const bars = state.get(key) ?? [];
      return response(payload({ symbol, bars }));
    };
    const result = await verifyWrite(readConfig(ENV), fetchImpl);
    assert.equal(result.count_before, 0);
    assert.equal(result.count_after_first, 1);
    assert.equal(result.count_after_upsert, 1);
    assert.equal(result.updated_close, 106);
    assert.equal(result.duplicate_prevented, true);
  });

  it("rejects a write whose read-back values differ", async () => {
    const fetchImpl = async (url, init) => {
      if (init?.method === "POST") {
        return response(payload({ symbol: FIXTURE.symbol, bars: [bar({ close: 999 })] }));
      }
      return response(payload({ symbol: FIXTURE.symbol, bars: [] }));
    };
    await assert.rejects(
      verifyWrite(readConfig(ENV), fetchImpl),
      (error) => error.exitCode === 1,
    );
  });
});
