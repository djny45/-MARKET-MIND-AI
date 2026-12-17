/**
 * Regression tests: autopilot pure logic — stage-mover ranking, rotation-rule
 * application, cadence math, operations-log line formats. No timer side
 * effects here; the panel owns the timers.
 */
import test from "node:test";
import assert from "node:assert/strict";

const {
  pickStageMover,
  stageScenario,
  applyAutoRotation,
  nextRunAt,
  formatCountdown,
  quotesRefreshLine,
  stageLine,
  scenarioLine,
  leagueStartLine,
  leagueSkippedLine,
  councilBroadcastLine,
  autopilotEnabledLine,
  autopilotDisabledLine,
  SCENARIO_THRESHOLD_PCT,
} = await import("../src/lib/autopilot.ts");
const { rotationStatus } = await import("../src/lib/supervisor.ts");

function quote(overrides = {}) {
  return {
    symbol: "BTCUSD",
    name: "Bitcoin",
    market_group: "crypto",
    currency: "USD",
    last: 42000,
    price: 42000,
    change_pct: 1.0,
    timestamp: "2026-01-05T11:00:00.000Z",
    event_at: "2026-01-05T11:00:00.000Z",
    retrieved_at: "2026-01-05T11:00:01.000Z",
    status: "LIVE",
    source: "provider-a",
    ...overrides,
  };
}

test("pickStageMover: biggest absolute verified mover wins, deterministically", () => {
  const mover = pickStageMover([
    quote({ symbol: "BTCUSD", change_pct: 1.0 }),
    quote({ symbol: "ETHUSD", change_pct: 4.9 }),
    quote({ symbol: "XAUUSD", change_pct: -2.0, market_group: "commodities" }),
  ]);
  assert.equal(mover.symbol, "ETHUSD");
  assert.equal(mover.change_pct, 4.9);

  // Tie on |change_pct| breaks on symbol ascending.
  const tie = pickStageMover([quote({ symbol: "SOLUSD", change_pct: -3 }), quote({ symbol: "ETHUSD", change_pct: 3 })]);
  assert.equal(tie.symbol, "ETHUSD");

  // Unverified quotes are never staged.
  assert.equal(pickStageMover([]), null);
  assert.equal(pickStageMover([quote({ status: "UNAVAILABLE", last: null, change_pct: null, source: null, stale: true })]), null);
  assert.equal(pickStageMover([quote({ change_pct: null, last: 1 })]), null);
});

test("stageScenario: one LONG/SHORT scenario per verified >= 2% mover", () => {
  assert.equal(SCENARIO_THRESHOLD_PCT, 2);
  assert.deepEqual(stageScenario(quote({ change_pct: 2.5 })), { symbol: "BTCUSD", side: "LONG", units: 1, changePct: 2.5 });
  assert.deepEqual(stageScenario(quote({ symbol: "ETHUSD", change_pct: -4.1 })), { symbol: "ETHUSD", side: "SHORT", units: 1, changePct: -4.1 });
  assert.equal(stageScenario(quote({ change_pct: 1.99 })), null);
  assert.equal(stageScenario(quote({ change_pct: -1.99 })), null);
  assert.equal(stageScenario(null), null);
  assert.equal(stageScenario(quote({ status: "UNAVAILABLE", last: null, source: null, stale: true, change_pct: 9 })), null);
});

function leagueRow(overrides = {}) {
  return {
    agentId: 214,
    callsign: "worker_214",
    codename: "Breakout Analyst 214",
    department: "market_structure",
    specialty: "breakout",
    family: "breakout_nbar",
    strategyLabel: "breakout18bar",
    returnPct: -3.1,
    winRatePct: 40,
    maxDrawdownPct: 8.2,
    sharpe: -0.4,
    trades: 22,
    barsConsumed: 500,
    symbol: "BTCUSD",
    interval: "4h",
    ...overrides,
  };
}

test("applyAutoRotation: auto-demote and auto-suspend per the supervisor rules", () => {
  const rows = [
    leagueRow({ agentId: 214, callsign: "worker_214", returnPct: -3.1, trades: 22 }),
    leagueRow({ agentId: 7, callsign: "worker_007", returnPct: 6.0, trades: 30 }),
    leagueRow({ agentId: 42, callsign: "worker_042", returnPct: -12.4, trades: 5 }),
  ];
  const { statuses, actions } = applyAutoRotation(rows, {});
  assert.equal(actions.length, 2);
  assert.equal(actions[0].callsign, "worker_214");
  assert.equal(actions[0].status, "demoted");
  assert.equal(
    actions[0].line,
    "autopilot: worker_214 demoted @ return −3.1% · rule: return<0 & trades≥10 · league 500×4h · automated",
  );
  assert.equal(actions[1].status, "suspended");
  assert.equal(
    actions[1].line,
    "autopilot: worker_042 suspended @ return −12.4% · rule: return<−10% · league 500×4h · automated",
  );
  assert.equal(statuses[214], "demoted");
  assert.equal(statuses[42], "suspended");
  assert.equal(statuses[7], undefined); // profitable agent untouched
});

test("applyAutoRotation is idempotent and never auto-reinstates", () => {
  const rows = [leagueRow({ agentId: 214, returnPct: -3.1, trades: 22 })];
  const first = applyAutoRotation(rows, {});
  const second = applyAutoRotation(rows, first.statuses);
  assert.equal(second.actions.length, 0); // already at the rule status

  // A previously manual demotion stays even if the agent turned profitable:
  // reinstatement is an operator action, never automated.
  const manualDemoted = { 214: "demoted" };
  const recovered = applyAutoRotation([leagueRow({ agentId: 214, returnPct: 5, trades: 30 })], manualDemoted);
  assert.equal(recovered.actions.length, 0);
  assert.equal(recovered.statuses[214], "demoted");

  // Rotation-rule agreement with the supervisor module on the same row.
  assert.equal(rotationStatus({ returnPct: -3.1, trades: 22 }), "demoted");
});

test("cadence math: next run anchored to last run, else now + cadence", () => {
  assert.equal(nextRunAt(1_000, null, 60_000), 61_000);
  assert.equal(nextRunAt(10_000, 1_000, 60_000), 61_000); // anchored, not "now"
});

test("countdown formatting is clamped and zero-padded", () => {
  assert.equal(formatCountdown(90_000), "01:30");
  assert.equal(formatCountdown(0), "00:00");
  assert.equal(formatCountdown(-5_000), "00:00");
  assert.equal(formatCountdown(59_499), "00:59");
  assert.equal(formatCountdown(1_800_000), "30:00");
});

test("operations-log lines match the documented formats", () => {
  assert.equal(quotesRefreshLine(17, true), "autopilot: quotes refreshed · 17 verified · sources unchanged");
  assert.equal(quotesRefreshLine(3, false), "autopilot: quotes refreshed · 3 verified · sources updated");
  assert.equal(stageLine({ symbol: "ETHUSD", change_pct: 4.9 }), "autopilot: stage → ETHUSD · +4.9% top mover · verified");
  assert.equal(stageLine({ symbol: "BTCUSD", change_pct: -2.3 }), "autopilot: stage → BTCUSD · −2.3% top mover · verified");
  assert.equal(
    scenarioLine({ symbol: "BTCUSD", side: "LONG", units: 1, changePct: 2.4 }),
    "autopilot: scenario logged · BTCUSD LONG 1 unit · hypothetical",
  );
  assert.equal(leagueStartLine("BTCUSD", "4h"), "autopilot: league re-run · BTCUSD 4h · methodology freqtrade-backtest-research · 550 agents · automated");
  assert.equal(leagueSkippedLine("verified bars unavailable"), "autopilot: league cycle skipped · verified bars unavailable");
  assert.equal(
    councilBroadcastLine({ codename: "Trend Analyst 001", strategyLabel: "trend_sma11_22", returnPct: 5.2 }),
    "council: top desk this cycle — Trend Analyst 001 (trend_sma11_22), +5.2% hypothetical · backtest · verified bars",
  );
  assert.equal(autopilotEnabledLine(), "autopilot: engaged · research automation · no execution path");
  assert.equal(autopilotDisabledLine(), "autopilot: disengaged · manual mode · research-only operations continue");
});
