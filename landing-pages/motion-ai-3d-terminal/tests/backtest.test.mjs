/**
 * Regression tests: deterministic backtest engine (golden replay).
 *
 * The golden fixture is SYNTHETIC AND TEST-ONLY (clearly named): production
 * code always consumes real verified bars from /api/research-bars. The
 * fixture exists so the replay is pinned to exact, hand-checkable metrics.
 * Run with: npm test (Node >= 22.18 type-stripping).
 */
import test from "node:test";
import assert from "node:assert/strict";

const { runBacktest, strategyForAgent, strategyLabel, workerNumericId, computeSignals, backtestProvenance } =
  await import("../src/lib/backtest.ts");
const { listTemplateWorkers } = await import("../src/lib/agentRegistry.ts");

// —— TEST-ONLY SYNTHETIC FIXTURE ———————————————————————————————
// Never used outside tests. Closes [100,110,120,130,120,110] with
// open=high=low=close make every signal and return hand-computable.
const SYNTHETIC_TEST_ONLY_GOLDEN_BARS = [100, 110, 120, 130, 120, 110].map((close, index) => ({
  timestamp: new Date(Date.UTC(2026, 0, 5, index)).toISOString(),
  open: close,
  high: close,
  low: close,
  close,
  volume: 1000,
}));

const COSTS = { feeBps: 2, slippageBps: 1 }; // costRate = 3bps per turn

test("golden replay: trend_sma(1,2) both-directions on the synthetic fixture is exact", () => {
  const result = runBacktest(SYNTHETIC_TEST_ONLY_GOLDEN_BARS, { family: "trend_sma", fast: 1, slow: 2 }, COSTS, "both");

  // Hand-derived expectation: long bar2->bar4 (close 110->120 exit, +9.0909%
  // gross minus 2 turns of 3bps), short bar5 (120->110, +8.3333% gross minus
  // 2 turns), final liquidation turn on the open short.
  assert.equal(result.tradeCount, 2);
  assert.equal(result.winRatePct, 100);
  assert.equal(result.barsConsumed, 6);

  // Long trade: gross (120/110-1)=9.0909% minus 0.06% costs = 9.0309%.
  const longTrade = result.trades[0];
  assert.equal(longTrade.direction, "long");
  assert.equal(longTrade.entryPrice, 110);
  assert.equal(longTrade.exitPrice, 120);
  assert.ok(Math.abs(longTrade.returnPct - 9.030909090909082) < 1e-9, `long return ${longTrade.returnPct}`);
  // Short trade: gross -(110/120-1)=8.3333% minus 0.06% costs = 8.2733%.
  const shortTrade = result.trades[1];
  assert.equal(shortTrade.direction, "short");
  assert.ok(Math.abs(shortTrade.returnPct - 8.273333333333337) < 1e-9, `short return ${shortTrade.returnPct}`);

  // Equity-curve metrics (compounded, cost turns included):
  assert.ok(Math.abs(result.totalReturnPct - 18.048456471872743) < 1e-9, `total return ${result.totalReturnPct}`);
  assert.ok(Math.abs(result.maxDrawdownPct - 7.6923076923076845) < 1e-9, `max dd ${result.maxDrawdownPct}`);
  assert.ok(Math.abs(result.sharpe - 0.48787418468865185) < 1e-9, `sharpe ${result.sharpe}`);
  assert.ok(Math.abs(result.avgTradePct - 8.652121212121209) < 1e-9);
  assert.ok(Math.abs(result.bestTradePct - 9.030909090909082) < 1e-9);
  assert.ok(Math.abs(result.worstTradePct - 8.273333333333337) < 1e-9);
  assert.equal(result.equityCurve.length, 7);
  assert.equal(result.equityCurve[0], 100);
  assert.deepEqual(result.costs, COSTS);
});

test("deterministic: identical inputs replay to identical metrics", () => {
  const params = { family: "trend_sma", fast: 1, slow: 2 };
  const a = runBacktest(SYNTHETIC_TEST_ONLY_GOLDEN_BARS, params, COSTS, "both");
  const b = runBacktest(SYNTHETIC_TEST_ONLY_GOLDEN_BARS, params, COSTS, "both");
  assert.deepEqual(a, b);
});

test("bias long-only suppresses the short trade", () => {
  const result = runBacktest(SYNTHETIC_TEST_ONLY_GOLDEN_BARS, { family: "trend_sma", fast: 1, slow: 2 }, COSTS, "long-only");
  assert.equal(result.tradeCount, 1);
  assert.equal(result.trades[0].direction, "long");
  assert.equal(result.winRatePct, 100);
  assert.ok(Math.abs(result.totalReturnPct - 9.028190818181825) < 1e-9, `ret ${result.totalReturnPct}`);
});

test("flat series: no trades, zero return, null sharpe (never invented)", () => {
  const flatBars = Array.from({ length: 12 }, (_, index) => ({
    timestamp: `t${index}`,
    open: 50, high: 50, low: 50, close: 50, volume: 1,
  }));
  const result = runBacktest(flatBars, { family: "trend_sma", fast: 2, slow: 4 });
  assert.equal(result.tradeCount, 0);
  assert.equal(result.totalReturnPct, 0);
  assert.equal(result.sharpe, null);
  assert.equal(result.maxDrawdownPct, 0);
  assert.equal(result.winRatePct, 0);
  assert.equal(result.avgTradePct, null);
});

test("signals never look ahead: bar i signal uses only bars[0..i]", () => {
  // Recomputing on each prefix must reproduce the same signal at its last
  // bar as the full-series pass — a lookahead would differ.
  for (const family of ["trend_sma", "momentum_roc", "mean_reversion_z", "breakout_nbar", "volatility_atr"]) {
    const params = family === "trend_sma" ? { family, fast: 1, slow: 2 }
      : family === "mean_reversion_z" ? { family, window: 2, threshold: 1 }
      : family === "volatility_atr" ? { family, window: 2, threshold: 1 }
      : family === "breakout_nbar" ? { family, window: 2 }
      : { family, window: 2 };
    const fullSignals = computeSignals(SYNTHETIC_TEST_ONLY_GOLDEN_BARS, params);
    for (let i = 0; i < SYNTHETIC_TEST_ONLY_GOLDEN_BARS.length; i += 1) {
      const prefixSignals = computeSignals(SYNTHETIC_TEST_ONLY_GOLDEN_BARS.slice(0, i + 1), params);
      assert.equal(prefixSignals[i], fullSignals[i], `${family} at bar ${i}`);
    }
  }
});

test("agent->strategy mapping is deterministic and documented", () => {
  const workers = listTemplateWorkers();
  // worker_001: department technical_analysis, specialty trend -> trend_sma,
  // seed 1: fast = 10 + 1%11 = 11, slow = fast + 10 + 1 = 22.
  const w1 = strategyForAgent(workers[0], workerNumericId(workers[0].id));
  assert.equal(w1.family, "trend_sma");
  assert.equal(w1.fast, 11);
  assert.equal(w1.slow, 22);
  assert.equal(strategyLabel(w1), "trend_sma11_22");

  // Department fallback: i=7 -> department foreign_exchange, specialty
  // (Math.floor(7/20)%28)=0 -> 'trend' — pick a worker whose specialty has
  // no direct family: i=1 -> department market_structure, specialty momentum
  // (direct) -> momentum_roc. Instead use a synthetic worker for the
  // department-only path.
  const deptOnly = strategyForAgent({ department: "macroeconomics", specialty: "seasonality" }, 42);
  assert.equal(deptOnly.family, "momentum_roc");

  const pullback = strategyForAgent({ department: "technical_analysis", specialty: "pullback" }, 5);
  assert.equal(pullback.family, "mean_reversion_z");

  // Determinism across calls and all 550 workers.
  for (const worker of workers) {
    const id = workerNumericId(worker.id);
    assert.deepEqual(strategyForAgent(worker, id), strategyForAgent(worker, id));
  }
  const labels = new Set(workers.map((worker) => strategyLabel(strategyForAgent(worker, workerNumericId(worker.id)))));
  assert.ok(labels.size > 0);
});

test("provenance label always carries the honest cost model", () => {
  assert.equal(backtestProvenance(), "backtest · hypothetical · verified bars · fees 2bps/slippage 1bp");
  assert.equal(backtestProvenance({ feeBps: 5, slippageBps: 2 }), "backtest · hypothetical · verified bars · fees 5bps/slippage 2bp");
});
