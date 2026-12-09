import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { DatabaseSync } from "node:sqlite";
import worker from "../src/index.ts";
import {
  ALLOWED_INTERVALS,
  MAX_ROWS_PER_SYMBOL,
  SYMBOL_PATTERN,
} from "../src/constants.ts";

const migrationSql = await readFile(
  new URL("../migrations/0001_research_ohlcv_bars.sql", import.meta.url),
  "utf8",
);

const fixture = {
  timestamp: "2026-12-04T08:00:00.000Z",
  retrieved_at: "2026-12-04T08:05:00.000Z",
  open: 100,
  high: 110,
  low: 95,
  close: 105,
  volume: 1234,
  source: "test-only-fixture",
  status: "historical",
};

function makeEnv(token = "worker-secret") {
  const db = new DatabaseSync(":memory:");
  db.exec(migrationSql);
  let calls = 0;

  const d1 = {
    prepare(sql) {
      return {
        bind(...values) {
          calls += 1;
          return {
            async all() {
              return { results: db.prepare(sql).all(...values), success: true };
            },
            async run() {
              const info = db.prepare(sql).run(...values);
              return { success: true, changes: Number(info.changes) };
            },
          };
        },
        async all() {
          calls += 1;
          return { results: db.prepare(sql).all(), success: true };
        },
        async run() {
          calls += 1;
          const info = db.prepare(sql).run();
          return { success: true, changes: Number(info.changes) };
        },
      };
    },
    async batch(statements) {
      calls += 1;
      db.exec("BEGIN");
      try {
        const results = [];
        for (const statement of statements) results.push(await statement.run());
        db.exec("COMMIT");
        return results;
      } catch (error) {
        db.exec("ROLLBACK");
        throw error;
      }
    },
  };

  return {
    env: {
      API_TOKEN: token,
      RESEARCH_DB: d1,
      ALLOWED_INGESTION_SOURCES: "test-only-fixture,eth-only-fixture,approved-provider,binance-public",
    },
    db,
    stats: { get calls() { return calls; } },
  };
}

function makeRequest(path = "/api/terminal/research-bars", init = {}, token = "worker-secret") {
  const headers = new Headers(init.headers);
  if (token) headers.set("authorization", `Bearer ${token}`);
  return new Request(`https://example.workers.dev${path}`, { ...init, headers });
}

async function call(path, init, token, env) {
  return worker.fetch(makeRequest(path, init, token), env);
}

describe("Cloudflare historical research Worker", () => {
  it("creates the D1 table and publishes the approved client contract", () => {
    const { db } = makeEnv();
    const columns = db.prepare("PRAGMA table_info(research_ohlcv_bars)").all().map((row) => row.name);
    for (const column of [
      "symbol", "interval", "timestamp", "retrieved_at", "open", "high",
      "low", "close", "volume", "source", "status",
    ]) {
      assert.ok(columns.includes(column), `missing column ${column}`);
    }
    assert.deepEqual([...ALLOWED_INTERVALS], ["15m", "1h", "4h", "1d"]);
    assert.equal(MAX_ROWS_PER_SYMBOL, 500);
    assert.ok(SYMBOL_PATTERN.test("EUR/USD"));
    assert.ok(SYMBOL_PATTERN.test("BTCUSD"));
  });

  it("enforces canonical timestamps and finite OHLCV with CHECK constraints", () => {
    const { db } = makeEnv();
    const insert = (overrides) => {
      const row = { ...fixture, ...overrides };
      return db.prepare(`
        INSERT INTO research_ohlcv_bars (
          symbol, interval, timestamp, retrieved_at,
          open, high, low, close, volume, source, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
      `).run(
        "BTCUSD", row.interval ?? "4h", row.timestamp, row.retrieved_at,
        row.open, row.high, row.low, row.close, row.volume,
        row.source, row.status,
      );
    };
    assert.throws(
      () => insert({ timestamp: "2026-12-04T10:00:00+02:00" }),
      /CHECK constraint failed/,
    );
    assert.throws(
      () => insert({ timestamp: "garbage" }),
      /CHECK constraint failed/,
    );
    assert.throws(
      () => insert({ retrieved_at: "garbage" }),
      /CHECK constraint failed/,
    );
    assert.throws(
      () => insert({ open: Number.POSITIVE_INFINITY }),
      /CHECK constraint failed/,
    );
    assert.throws(
      () => insert({ volume: Number.POSITIVE_INFINITY }),
      /CHECK constraint failed/,
    );
    assert.throws(
      () => insert({ interval: "5m" }),
      /CHECK constraint failed/,
    );
    const stored = db.prepare("SELECT COUNT(*) AS count FROM research_ohlcv_bars").get();
    assert.equal(stored.count, 0);
  });

  it("rejects unauthorized reads and writes before touching D1", async () => {
    for (const token of [null, "wrong-secret"]) {
      const { env, stats } = makeEnv();
      const read = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {}, token, env);
      assert.equal(read.status, 401);
      const write = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {
        method: "POST",
        body: JSON.stringify({ bars: [fixture] }),
      }, token, env);
      assert.equal(write.status, 401);
      assert.equal(stats.calls, 0);
    }
  });

  it("fails closed when the configured API token is missing or blank", async () => {
    for (const configured of [undefined, "", "   "]) {
      const { env, stats } = makeEnv();
      env.API_TOKEN = configured;
      for (const method of ["GET", "POST"]) {
        const response = await worker.fetch(new Request(
          "https://example.workers.dev/api/terminal/research-bars?symbol=BTCUSD&interval=4h",
          {
            method,
            headers: { authorization: "Bearer worker-secret" },
            body: method === "POST" ? JSON.stringify({ bars: [fixture] }) : undefined,
          },
        ), env);
        assert.equal(response.status, 401, `${String(configured)} ${method}`);
        assert.deepEqual(await response.json(), { detail: "Unauthorized", bars: [] });
      }
      assert.equal(stats.calls, 0);
    }
  });

  it("rejects malformed authorization headers before touching D1", async () => {
    const malformed = [
      null,
      "",
      "Bearer",
      "Bearer ",
      "Bearer    ",
      "Token worker-secret",
      "Basic worker-secret",
      "Bearer wrong-secret",
      "Bearer worker-secret extra",
      "worker-secret",
    ];
    for (const authorization of malformed) {
      const { env, stats } = makeEnv();
      for (const method of ["GET", "POST"]) {
        const headers = {};
        if (authorization !== null) headers.authorization = authorization;
        const response = await worker.fetch(new Request(
          "https://example.workers.dev/api/terminal/research-bars?symbol=BTCUSD&interval=4h",
          {
            method,
            headers,
            body: method === "POST" ? JSON.stringify({ bars: [fixture] }) : undefined,
          },
        ), env);
        assert.equal(response.status, 401, `${String(authorization)} ${method}`);
      }
      assert.equal(stats.calls, 0);
    }
  });

  it("accepts a valid bearer token on reads and writes", async () => {
    const { env } = makeEnv();
    const read = await call(
      "/api/terminal/research-bars?symbol=BTCUSD&interval=4h",
      {},
      "worker-secret",
      env,
    );
    assert.equal(read.status, 200);
    const write = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {
      method: "POST",
      body: JSON.stringify({ bars: [fixture] }),
    }, "worker-secret", env);
    assert.equal(write.status, 200);
  });

  it("validates symbol, interval and limit", async () => {
    const { env } = makeEnv();
    for (const query of [
      "symbol=BAD!!&interval=4h&limit=500",
      "symbol=BTCUSD&interval=5m&limit=500",
      "symbol=BTCUSD&interval=4h&limit=501",
    ]) {
      const response = await call(`/api/terminal/research-bars?${query}`, {}, "worker-secret", env);
      assert.equal(response.status, 400, query);
      const payload = await response.json();
      assert.deepEqual(payload.bars, []);
    }
  });

  it("returns an explicit empty read", async () => {
    const { env } = makeEnv();
    const response = await call(
      "/api/terminal/research-bars?symbol=BTCUSD&interval=4h&limit=500",
      {},
      "worker-secret",
      env,
    );
    assert.equal(response.status, 200);
    const payload = await response.json();
    assert.equal(payload.symbol, "BTCUSD");
    assert.equal(payload.interval, "4h");
    assert.equal(payload.available, false);
    assert.equal(payload.count, 0);
    assert.deepEqual(payload.bars, []);
    assert.equal(payload.status, "unavailable");
  });

  it("persists valid bars on POST and reads them back on GET", async () => {
    const { env, db } = makeEnv();
    const url = "/api/terminal/research-bars?symbol=BTCUSD&interval=4h&limit=500";
    const write = await call(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ bars: [fixture] }),
    }, "worker-secret", env);
    assert.equal(write.status, 200);
    const written = await write.json();
    assert.equal(written.available, true);
    assert.equal(written.count, 1);
    assert.equal(written.bars[0].source, "test-only-fixture");
    assert.equal(written.bars[0].status, "historical");

    const stored = db.prepare(
      "SELECT COUNT(*) AS count FROM research_ohlcv_bars WHERE symbol = ? AND interval = ?",
    ).get("BTCUSD", "4h");
    assert.equal(stored.count, 1);

    const read = await call(url, {}, "worker-secret", env);
    assert.equal(read.status, 200);
    const payload = await read.json();
    assert.equal(payload.available, true);
    assert.equal(payload.count, 1);
    assert.equal(payload.bars[0].timestamp, fixture.timestamp);
    assert.equal(payload.bars[0].retrieved_at, fixture.retrieved_at);
    assert.equal(payload.bars[0].close, fixture.close);
  });

  it("keeps per-symbol ingestion isolated across instruments", async () => {
    const { env, db } = makeEnv();
    const ethFixture = {
      ...fixture,
      open: 200,
      high: 220,
      low: 190,
      close: 210,
      volume: 5,
      source: "eth-only-fixture",
    };
    for (const [symbol, bar] of [["BTCUSD", fixture], ["ETHUSD", ethFixture]]) {
      const response = await call(
        `/api/terminal/research-bars?symbol=${symbol}&interval=4h`,
        {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ bars: [bar] }),
        },
        "worker-secret",
        env,
      );
      assert.equal(response.status, 200);
    }
    const total = db.prepare("SELECT COUNT(*) AS count FROM research_ohlcv_bars").get();
    assert.equal(total.count, 2);

    for (const [symbol, expected] of [["BTCUSD", fixture], ["ETHUSD", ethFixture]]) {
      const response = await call(
        `/api/terminal/research-bars?symbol=${symbol}&interval=4h`,
        {},
        "worker-secret",
        env,
      );
      assert.equal(response.status, 200);
      const payload = await response.json();
      assert.equal(payload.count, 1);
      assert.equal(payload.bars[0].close, expected.close);
      assert.equal(payload.bars[0].source, expected.source);
    }
  });

  it("retains separate observations for different providers at the same timestamp", async () => {
    const { env, db } = makeEnv();
    env.ALLOWED_INGESTION_SOURCES = "approved-provider,binance-public";
    const url = "/api/terminal/research-bars?symbol=BTCUSD&interval=4h";
    const first = await call(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ bars: [{ ...fixture, source: "approved-provider", close: 105 }] }),
    }, "worker-secret", env);
    assert.equal(first.status, 200);
    const second = await call(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        bars: [{
          ...fixture,
          source: "binance-public",
          close: 106,
          high: 112,
          retrieved_at: "2026-12-04T08:10:00.000Z",
        }],
      }),
    }, "worker-secret", env);
    assert.equal(second.status, 200);
    const stored = db.prepare(
      "SELECT source, close FROM research_ohlcv_bars ORDER BY source",
    ).all();
    assert.deepEqual(
      stored.map((row) => ({ source: row.source, close: row.close })),
      [
        { source: "approved-provider", close: 105 },
        { source: "binance-public", close: 106 },
      ],
    );
    const read = await call(url, {}, "worker-secret", env);
    const payload = await read.json();
    assert.equal(payload.count, 2);
    assert.equal(payload.source, "mixed");
  });

  it("canonicalizes offset timestamps before storing them", async () => {
    const { env, db } = makeEnv();
    const response = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        bars: [{
          ...fixture,
          timestamp: "2026-12-04T10:00:00+02:00",
          retrieved_at: "2026-12-04T10:05:00+02:00",
        }],
      }),
    }, "worker-secret", env);
    assert.equal(response.status, 200);
    const stored = db.prepare(
      "SELECT timestamp, retrieved_at FROM research_ohlcv_bars WHERE symbol = ? AND interval = ?",
    ).get("BTCUSD", "4h");
    assert.equal(stored.timestamp, "2026-12-04T08:00:00.000Z");
    assert.equal(stored.retrieved_at, "2026-12-04T08:05:00.000Z");
  });

  it("upserts one row per candle instead of duplicating sources", async () => {
    const { env, db } = makeEnv();
    const url = "/api/terminal/research-bars?symbol=BTCUSD&interval=4h";
    const first = await call(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ bars: [fixture] }),
    }, "worker-secret", env);
    assert.equal(first.status, 200);
    const changed = { ...fixture, close: 111, high: 112, retrieved_at: "2026-12-04T08:06:00.000Z" };
    const second = await call(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ bars: [changed] }),
    }, "worker-secret", env);
    assert.equal(second.status, 200);
    const payload = await second.json();
    assert.equal(payload.count, 1);
    assert.equal(payload.bars[0].close, 111);
    const stored = db.prepare("SELECT COUNT(*) AS count FROM research_ohlcv_bars").get();
    assert.equal(stored.count, 1);
  });

  it("withholds rows that fail provenance validation even if D1 checks are bypassed", async () => {
    const { env, db } = makeEnv();
    db.exec("PRAGMA ignore_check_constraints = ON");
    db.prepare(`
      INSERT INTO research_ohlcv_bars (
        symbol, interval, timestamp, retrieved_at,
        open, high, low, close, volume, source, status
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'historical')
    `).run(
      "BTCUSD", "4h", "2026-12-04T08:00:00.000Z", "2026-12-04T08:05:00.000Z",
      100, 90, 95, 105, 1234, "bad-row",
    );
    db.exec("PRAGMA ignore_check_constraints = OFF");
    const response = await call(
      "/api/terminal/research-bars?symbol=BTCUSD&interval=4h",
      {},
      "worker-secret",
      env,
    );
    assert.equal(response.status, 200);
    const payload = await response.json();
    assert.equal(payload.count, 0);
    assert.deepEqual(payload.bars, []);
    assert.match(payload.warning, /failed provenance validation/);
  });

  it("rolls back the whole batch when one write fails", async () => {
    const { env, db } = makeEnv();
    env.ALLOWED_INGESTION_SOURCES = "test-only-fixture,reject-me";
    db.exec(`
      CREATE TRIGGER reject_provider
      BEFORE INSERT ON research_ohlcv_bars
      WHEN NEW.source = 'reject-me'
      BEGIN
        SELECT RAISE(ABORT, 'provider rejected');
      END;
    `);
    const response = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        bars: [fixture, { ...fixture, timestamp: "2026-12-04T08:15:00.000Z", retrieved_at: "2026-12-04T08:20:00.000Z", source: "reject-me" }],
      }),
    }, "worker-secret", env);
    assert.equal(response.status, 502);
    const stored = db.prepare("SELECT COUNT(*) AS count FROM research_ohlcv_bars").get();
    assert.equal(stored.count, 0);
  });

  it("defaults ingestion and reads to the 4h interval", async () => {
    const { env } = makeEnv();
    const response = await call("/api/terminal/research-bars?symbol=BTCUSD", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ bars: [fixture] }),
    }, "worker-secret", env);
    assert.equal(response.status, 200);
    const payload = await response.json();
    assert.equal(payload.interval, "4h");
    assert.equal(payload.count, 1);

    const read = await call(
      "/api/terminal/research-bars?symbol=BTCUSD",
      {},
      "worker-secret",
      env,
    );
    assert.equal(read.status, 200);
    const readPayload = await read.json();
    assert.equal(readPayload.interval, "4h");
    assert.equal(readPayload.count, 1);
  });

  it("rejects malformed bars without writing rows", async () => {
    const { env, db } = makeEnv();
    const invalidBars = [
      { ...fixture, high: 90 },
      { ...fixture, status: "live" },
      { ...fixture, open: 0 },
      { ...fixture, high: 0 },
      { ...fixture, low: 0 },
      { ...fixture, close: 0 },
    ];
    for (const bar of invalidBars) {
      const response = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ bars: [bar] }),
      }, "worker-secret", env);
      assert.equal(response.status, 400);
    }
    const stored = db.prepare("SELECT COUNT(*) AS count FROM research_ohlcv_bars").get();
    assert.equal(stored.count, 0);
  });

  it("enforces the configured ingestion source allowlist on writes only", async () => {
    const { env, db } = makeEnv();
    env.ALLOWED_INGESTION_SOURCES = " approved-provider, binance-public ";
    const rejected = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ bars: [fixture] }),
    }, "worker-secret", env);
    assert.equal(rejected.status, 400);
    assert.match((await rejected.json()).detail, /source is not in ALLOWED_INGESTION_SOURCES/);
    let stored = db.prepare("SELECT COUNT(*) AS count FROM research_ohlcv_bars").get();
    assert.equal(stored.count, 0);

    const accepted = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ bars: [{ ...fixture, source: "approved-provider" }] }),
    }, "worker-secret", env);
    assert.equal(accepted.status, 200);
    stored = db.prepare("SELECT COUNT(*) AS count FROM research_ohlcv_bars").get();
    assert.equal(stored.count, 1);

    db.prepare(`
      INSERT INTO research_ohlcv_bars (
        symbol, interval, timestamp, retrieved_at,
        open, high, low, close, volume, source, status
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    `).run(
      "BTCUSD", "4h", "2026-12-04T12:00:00.000Z", "2026-12-04T12:05:00.000Z",
      100, 110, 95, 105, 1234, "legacy-source", "historical",
    );
    const read = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {}, "worker-secret", env);
    assert.equal(read.status, 200);
    const readPayload = await read.json();
    assert.equal(readPayload.count, 2);
    assert.deepEqual(
      readPayload.bars.map((bar) => bar.source).sort(),
      ["approved-provider", "legacy-source"],
    );
  });

  it("fails closed on ingestion when no source allowlist is configured", async () => {
    const { env, db } = makeEnv();
    env.ALLOWED_INGESTION_SOURCES = undefined;
    const response = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ bars: [fixture] }),
    }, "worker-secret", env);
    assert.equal(response.status, 400);
    assert.match((await response.json()).detail, /source is not in ALLOWED_INGESTION_SOURCES/);
    const stored = db.prepare("SELECT COUNT(*) AS count FROM research_ohlcv_bars").get();
    assert.equal(stored.count, 0);
    const read = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {}, "worker-secret", env);
    assert.equal(read.status, 200);
    assert.equal((await read.json()).count, 0);
  });

  it("rejects missing payload and oversized batches", async () => {
    const { env } = makeEnv();
    const missing = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({}),
    }, "worker-secret", env);
    assert.equal(missing.status, 400);

    const bars = Array.from({ length: MAX_ROWS_PER_SYMBOL + 1 }, (_, index) => ({
      ...fixture,
      timestamp: new Date(Date.parse(fixture.timestamp) + index * 60_000).toISOString(),
    }));
    const oversized = await call("/api/terminal/research-bars?symbol=BTCUSD&interval=4h", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ bars }),
    }, "worker-secret", env);
    assert.equal(oversized.status, 400);
  });

  it("rejects wrong paths and methods", async () => {
    const { env } = makeEnv();
    assert.equal((await call("/health", {}, "worker-secret", env)).status, 404);
    assert.equal((await call("/api/terminal/research-bars?symbol=BTCUSD", {
      method: "DELETE",
    }, "worker-secret", env)).status, 405);
  });
});
