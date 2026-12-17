/**
 * Regression tests: supervisor desk league — rotation rules, audit lines,
 * deterministic per-agent league rows.
 */
import test from "node:test";
import assert from "node:assert/strict";

const { rotationStatus, auditLine, leagueRowForWorker, buildLeague, sortLeague, DEMOTE_MIN_TRADES } =
  await import("../src/lib/supervisor.ts");
const { listTemplateWorkers } = await import("../src/lib/agentRegistry.ts");

function row(overrides = {}) {
  return {
    agentId: 1,
    callsign: "worker_123",
    codename: "Trend Analyst 123",
    department: "technical_analysis",
    specialty: "trend",
    family: "trend_sma",
    strategyLabel: "trend_sma11_22",
    returnPct: -4.2,
    winRatePct: 40,
    maxDrawdownPct: 9.1,
    sharpe: -0.3,
    trades: 18,
    barsConsumed: 500,
    symbol: "BTCUSD",
    interval: "4h",
    ...overrides,
  };
}

test("rotation rules: demoted when return < 0 and trades >= 10", () => {
  assert.equal(rotationStatus(row({ returnPct: -0.1, trades: 10 })), "demoted");
  assert.equal(rotationStatus(row({ returnPct: -4.2, trades: 18 })), "demoted");
  // Below the trade floor: too few verified trades to judge.
  assert.equal(rotationStatus(row({ returnPct: -4.2, trades: 9 })), "active");
  assert.equal(rotationStatus(row({ returnPct: 0, trades: 40 })), "active");
  assert.equal(rotationStatus(row({ returnPct: 0.01, trades: 40 })), "active");
  assert.equal(DEMOTE_MIN_TRADES, 10);
});

test("rotation rules: suspended when return < -10% regardless of trades", () => {
  assert.equal(rotationStatus(row({ returnPct: -10.01, trades: 2 })), "suspended");
  assert.equal(rotationStatus(row({ returnPct: -25, trades: 50 })), "suspended");
  // Exactly -10% is not past the suspension threshold.
  assert.equal(rotationStatus(row({ returnPct: -10, trades: 50 })), "demoted");
});

test("audit line matches the documented format", () => {
  assert.equal(
    auditLine(row(), "demoted", "manual"),
    "audit: worker_123 demoted @ return −4.2% · backtest window 500×4h · operator manual",
  );
  assert.equal(
    auditLine(row({ returnPct: 6.3, callsign: "worker_007" }), "reinstated", "manual"),
    "audit: worker_007 reinstated @ return +6.3% · backtest window 500×4h · operator manual",
  );
  assert.equal(
    auditLine(row({ returnPct: -12.4, callsign: "worker_042", trades: 3 }), "suspended", "bulk"),
    "audit: worker_042 suspended @ return −12.4% · backtest window 500×4h · operator bulk",
  );
});

// —— TEST-ONLY SYNTHETIC BARS ———————————————————————————————
// The league consumes verified bars in production; here a fixed synthetic
// series keeps the row math deterministic and checkable.
const SYNTHETIC_TEST_ONLY_LEAGUE_BARS = Array.from({ length: 40 }, (_, i) => {
  const drift = i < 25 ? 100 + i * 2 : 150 - (i - 25) * 2;
  const close = Math.max(1, drift);
  return { timestamp: `t${i}`, open: close, high: close, low: close, close, volume: 10 };
});

test("leagueRowForWorker is deterministic and carries honest provenance fields", () => {
  const workers = listTemplateWorkers();
  const w = workers[0];
  const a = leagueRowForWorker(w, SYNTHETIC_TEST_ONLY_LEAGUE_BARS, "4h", "BTCUSD");
  const b = leagueRowForWorker(w, SYNTHETIC_TEST_ONLY_LEAGUE_BARS, "4h", "BTCUSD");
  assert.deepEqual(a, b);
  assert.equal(a.callsign, "worker_001");
  assert.equal(a.barsConsumed, 40);
  assert.equal(a.symbol, "BTCUSD");
  assert.equal(a.interval, "4h");
  assert.equal(a.strategyLabel, "trend_sma11_22");
  assert.ok(Number.isFinite(a.returnPct));
  assert.ok(Number.isFinite(a.winRatePct));
  assert.ok(a.maxDrawdownPct >= 0);
});

test("buildLeague covers all 550 agents and is stable", () => {
  const workers = listTemplateWorkers();
  const rows = buildLeague(workers, SYNTHETIC_TEST_ONLY_LEAGUE_BARS, "4h", "BTCUSD");
  assert.equal(rows.length, 550);
  assert.equal(new Set(rows.map((r) => r.callsign)).size, 550);
  const sorted = sortLeague(rows, "return", "desc");
  assert.ok(sorted[0].returnPct >= sorted[549].returnPct);
  const byTrades = sortLeague(rows, "trades", "asc");
  assert.ok(byTrades[0].trades <= byTrades[549].trades);
  // Sorted output is a permutation, not a mutation of the input order.
  assert.deepEqual(sortLeague(rows, "agent", "asc").map((r) => r.callsign), rows.map((r) => r.callsign));
});
