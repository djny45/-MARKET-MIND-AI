/**
 * Deterministic backtest replay engine (research-only).
 *
 * Replays parameterized long/short/flat strategies over VERIFIED historical
 * bars only (as served by /api/research-bars). The engine is pure and
 * deterministic: identical bars + identical parameters -> identical metrics.
 * Nothing here is or can be connected to an execution path: there are no
 * orders, no broker calls, no wallet functions — only arithmetic on history.
 *
 * Cost model (identical for every run, labeled in the UI):
 *   - feeBps  : bps of traded notional charged per fill
 *   - slippageBps : bps of adverse fill adjustment per fill
 *   - one position change costs (feeBps + slippageBps) * |Δexposure| / 1e4
 *
 * Mechanics (documented, no lookahead):
 *   - signals are computed from bars[0..i] at the close of bar i
 *   - the resulting exposure takes effect for the close-to-close return of
 *     bar i+1 (positions are never taken on the bar whose data produced
 *     the signal)
 *   - exposure is +1 (long), -1 (short) or 0 (flat), constrained by bias
 *   - equity compounds multiplicatively from a 100 start
 *   - a final liquidation turn is charged so open positions never carry
 *     "free" exits
 *
 * All metrics are BACKTEST results of deterministic strategies derived from
 * each agent template's specialty. They are hypothetical, never live.
 */

import { detectChartPatterns, type PatternKind } from "./patterns";
import type { LiquidityFeatures } from "./liquidity";

export type BacktestBar = {
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type StrategyFamily =
  | "trend_sma"
  | "momentum_roc"
  | "mean_reversion_z"
  | "breakout_nbar"
  | "volatility_atr"
  | "chart_pattern";

export const STRATEGY_FAMILIES: StrategyFamily[] = [
  "trend_sma",
  "momentum_roc",
  "mean_reversion_z",
  "breakout_nbar",
  "volatility_atr",
  "chart_pattern",
];

export type Bias = "both" | "long-only" | "short-only";

export type BacktestParams = {
  family: StrategyFamily;
  /** trend_sma / volatility_atr: fast + slow (volatility_atr uses window). */
  fast?: number;
  slow?: number;
  /** momentum_roc period; mean_reversion_z window; breakout_nbar lookback; volatility_atr window. */
  window?: number;
  /** mean_reversion_z z threshold; volatility_atr ATR multiple; chart_pattern pattern kind + window. */
  threshold?: number;
  /** chart_pattern: which pattern to trade the breakout of. */
  pattern?: PatternKind;
};

export type CostModel = { feeBps: number; slippageBps: number };

/** Identical cost assumptions for every run; labeled in every surface. */
export const DEFAULT_COSTS: CostModel = { feeBps: 2, slippageBps: 1 };

export type BacktestTrade = {
  entryTime: string;
  exitTime: string;
  /** Signal-bar close in, signal-bar close out (documented marking). */
  entryPrice: number;
  exitPrice: number;
  direction: "long" | "short";
  returnPct: number;
};

export type BacktestResult = {
  barsConsumed: number;
  totalReturnPct: number;
  tradeCount: number;
  winRatePct: number;
  maxDrawdownPct: number;
  /** Mean/std of per-bar equity returns, risk-free rate 0. Not annualized. */
  sharpe: number | null;
  avgTradePct: number | null;
  bestTradePct: number | null;
  worstTradePct: number | null;
  equityCurve: number[];
  trades: BacktestTrade[];
  params: BacktestParams;
  costs: CostModel;
  bias: Bias;
};

function sma(closes: number[], index: number, period: number): number | null {
  if (index + 1 < period) return null;
  let sum = 0;
  for (let i = index - period + 1; i <= index; i += 1) sum += closes[i]!;
  return sum / period;
}

function stdev(closes: number[], index: number, period: number, mean: number): number | null {
  if (index + 1 < period) return null;
  let acc = 0;
  for (let i = index - period + 1; i <= index; i += 1) acc += (closes[i]! - mean) ** 2;
  return Math.sqrt(acc / period);
}

function atr(bars: BacktestBar[], index: number, period: number): number | null {
  if (index < 1 || index + 1 < period) return null;
  let acc = 0;
  let count = 0;
  for (let i = index - period + 1; i <= index; i += 1) {
    if (i < 1) return null;
    const prevClose = bars[i - 1]!.close;
    const bar = bars[i]!;
    acc += Math.max(bar.high - bar.low, Math.abs(bar.high - prevClose), Math.abs(bar.low - prevClose));
    count += 1;
  }
  return count > 0 ? acc / count : null;
}

/**
 * Deterministic signal series: sig[i] ∈ {-1, 0, +1} computed ONLY from
 * bars[0..i]. Each family implements the textbook reading of its name:
 *   trend_sma        : +1 while fast SMA > slow SMA, -1 while below
 *   momentum_roc     : +1 while rate-of-change > 0, -1 while below
 *   mean_reversion_z : +1 when close z-score < -threshold, -1 when > +threshold, else 0
 *   breakout_nbar    : +1 after a close above the prior N-bar high, -1 after a
 *                      close below the prior N-bar low (held until the opposite breakout)
 *   volatility_atr   : trend sign (close vs SMA) but only while current ATR is
 *                      >= threshold x the running mean ATR observed so far
 */
export function computeSignals(
  bars: BacktestBar[],
  params: BacktestParams,
  liquidity?: { features: LiquidityFeatures; blocked: boolean },
): number[] {
  const n = bars.length;
  const closes = bars.map((bar) => bar.close);
  const signals = new Array<number>(n).fill(0);

  const family = params.family;
  if (family === "trend_sma") {
    const fast = Math.max(1, params.fast ?? 20);
    const slow = Math.max(fast + 1, params.slow ?? 50);
    for (let i = 0; i < n; i += 1) {
      const fastValue = sma(closes, i, fast);
      const slowValue = sma(closes, i, slow);
      if (fastValue === null || slowValue === null) continue;
      signals[i] = fastValue > slowValue ? 1 : fastValue < slowValue ? -1 : 0;
    }
  } else if (family === "momentum_roc") {
    const period = Math.max(1, params.window ?? 12);
    for (let i = 0; i < n; i += 1) {
      if (i < period) continue;
      const base = closes[i - period]!;
      if (base <= 0) continue;
      const roc = closes[i]! / base - 1;
      signals[i] = roc > 0 ? 1 : roc < 0 ? -1 : 0;
    }
  } else if (family === "mean_reversion_z") {
    const window = Math.max(2, params.window ?? 20);
    const threshold = params.threshold ?? 2;
    for (let i = 0; i < n; i += 1) {
      const mean = sma(closes, i, window);
      if (mean === null) continue;
      const sd = stdev(closes, i, window, mean);
      if (sd === null || sd === 0) continue;
      const z = (closes[i]! - mean) / sd;
      signals[i] = z < -threshold ? 1 : z > threshold ? -1 : 0;
    }
  } else if (family === "breakout_nbar") {
    const lookback = Math.max(1, params.window ?? 20);
    let held = 0;
    for (let i = 0; i < n; i += 1) {
      if (i >= lookback) {
        let high = -Infinity;
        let low = Infinity;
        for (let j = i - lookback; j < i; j += 1) {
          high = Math.max(high, bars[j]!.high);
          low = Math.min(low, bars[j]!.low);
        }
        if (closes[i]! > high) held = 1;
        else if (closes[i]! < low) held = -1;
      }
      signals[i] = held;
    }
  } else if (params.family === "volatility_atr") {
    const window = Math.max(2, params.window ?? 14);
    const mult = Math.max(0.1, params.threshold ?? 1);
    let atrSum = 0;
    let atrCount = 0;
    for (let i = 0; i < n; i += 1) {
      const current = atr(bars, i, window);
      if (current !== null) {
        atrSum += current;
        atrCount += 1;
        const atrMean = atrSum / atrCount;
        const trendLine = sma(closes, i, window);
        if (trendLine !== null) {
          signals[i] = current >= mult * atrMean ? (closes[i]! > trendLine ? 1 : closes[i]! < trendLine ? -1 : 0) : 0;
        }
      }
    }
  } else if (params.family === "chart_pattern") {
    const patterns = detectChartPatterns(bars, params.window ?? 120, 8);
    const pattern = patterns[0];
    if (pattern) {
      const upper = pattern.upper ?? pattern.anchor;
      const lower = pattern.lower ?? pattern.anchor;
      for (let i = 0; i < n; i += 1) {
        signals[i] = closes[i]! > upper ? 1 : closes[i]! < lower ? -1 : 0;
      }
    }
  }
  if (liquidity?.blocked) {
    for (let i = 0; i < n; i += 1) signals[i] = 0;
  }
  return signals;
}

function constrainBias(signal: number, bias: Bias): number {
  if (bias === "long-only") return signal > 0 ? 1 : 0;
  if (bias === "short-only") return signal < 0 ? -1 : 0;
  return signal;
}

export function runBacktest(
  bars: BacktestBar[],
  params: BacktestParams,
  costs: CostModel = DEFAULT_COSTS,
  bias: Bias = "both",
): BacktestResult {
  const n = bars.length;
  const costRate = (costs.feeBps + costs.slippageBps) / 1e4;
  const signals = computeSignals(bars, params);

  // Exposure effective during bar i (i >= 1), decided by signal[i-1].
  const exposure = new Array<number>(n).fill(0);
  for (let i = 1; i < n; i += 1) exposure[i] = constrainBias(signals[i - 1]!, bias);

  const equityCurve: number[] = [100];
  const perBarReturns: number[] = [];
  let previousExposure = 0;
  for (let i = 1; i < n; i += 1) {
    const current = exposure[i]!;
    const barReturn = bars[i - 1]!.close > 0 ? bars[i]!.close / bars[i - 1]!.close - 1 : 0;
    const eqReturn = current * barReturn - Math.abs(current - previousExposure) * costRate;
    perBarReturns.push(eqReturn);
    equityCurve.push(equityCurve[equityCurve.length - 1]! * (1 + eqReturn));
    previousExposure = current;
  }
  // Final liquidation turn: an open position never exits for free.
  if (n > 1 && previousExposure !== 0) {
    const liquidation = -Math.abs(previousExposure) * costRate;
    perBarReturns.push(liquidation);
    equityCurve.push(equityCurve[equityCurve.length - 1]! * (1 + liquidation));
  }

  // Trades: maximal runs of constant nonzero exposure, marked at the close of
  // the bar before the run starts (entry) and the close of its last bar (exit).
  const trades: BacktestTrade[] = [];
  let runStart = -1;
  let runExposure = 0;
  const flush = (endIndex: number) => {
    if (runStart <= 0) return;
    const entryIndex = runStart - 1;
    const entryPrice = bars[entryIndex]!.close;
    const exitPrice = bars[endIndex]!.close;
    const gross = runExposure * (exitPrice / entryPrice - 1);
    const net = (gross - 2 * costRate) * 100;
    trades.push({
      entryTime: bars[entryIndex]!.timestamp,
      exitTime: bars[endIndex]!.timestamp,
      entryPrice,
      exitPrice,
      direction: runExposure > 0 ? "long" : "short",
      returnPct: net,
    });
  };
  for (let i = 1; i < n; i += 1) {
    const current = exposure[i]!;
    if (current !== 0) {
      if (runExposure === 0) {
        runStart = i;
        runExposure = current;
      } else if (current !== runExposure) {
        flush(i - 1);
        runStart = i;
        runExposure = current;
      }
    } else if (runExposure !== 0) {
      flush(i - 1);
      runExposure = 0;
    }
  }
  if (runExposure !== 0 && n > 1) flush(n - 1);

  const finalEquity = equityCurve[equityCurve.length - 1]!;
  const totalReturnPct = (finalEquity / 100 - 1) * 100;

  let peak = equityCurve[0]!;
  let maxDrawdownPct = 0;
  for (const value of equityCurve) {
    peak = Math.max(peak, value);
    if (peak > 0) maxDrawdownPct = Math.max(maxDrawdownPct, ((peak - value) / peak) * 100);
  }

  let sharpe: number | null = null;
  if (perBarReturns.length >= 2) {
    const mean = perBarReturns.reduce((a, b) => a + b, 0) / perBarReturns.length;
    let variance = 0;
    for (const value of perBarReturns) variance += (value - mean) ** 2;
    variance /= perBarReturns.length;
    const sd = Math.sqrt(variance);
    sharpe = sd > 0 ? mean / sd : null;
  }

  const winners = trades.filter((trade) => trade.returnPct > 0).length;
  const returns = trades.map((trade) => trade.returnPct);

  return {
    barsConsumed: n,
    totalReturnPct,
    tradeCount: trades.length,
    winRatePct: trades.length > 0 ? (winners / trades.length) * 100 : 0,
    maxDrawdownPct,
    sharpe,
    avgTradePct: returns.length > 0 ? returns.reduce((a, b) => a + b, 0) / returns.length : null,
    bestTradePct: returns.length > 0 ? Math.max(...returns) : null,
    worstTradePct: returns.length > 0 ? Math.min(...returns) : null,
    equityCurve,
    trades,
    params,
    costs,
    bias,
  };
}

// ---------------------------------------------------------------------------
// Deterministic agent-department -> strategy mapping (documented).
//
// Every agent department maps to a parameterized strategy family derived
// from its specialty. The mapping is pure and documented so any two
// observers derive the identical strategy for the identical agent:
//   1. A specialty that names a family directly (trend, momentum,
//      mean_reversion, breakout, volatility, pullback) picks that family;
//      pullback maps to mean_reversion_z (pullbacks are reversion trades).
//   2. Otherwise the department picks the family from the table below.
//   3. Parameters are a pure function of the worker's numeric id.
// ---------------------------------------------------------------------------

type StrategySource = { specialty?: string; department?: string };

const SPECIALTY_FAMILY: Record<string, StrategyFamily> = {
  trend: "trend_sma",
  momentum: "momentum_roc",
  mean_reversion: "mean_reversion_z",
  breakout: "breakout_nbar",
  pullback: "mean_reversion_z",
  volatility: "volatility_atr",
};

const DEPARTMENT_FAMILY: Record<string, StrategyFamily> = {
  technical_analysis: "trend_sma",
  market_structure: "breakout_nbar",
  volume_liquidity: "momentum_roc",
  volatility: "volatility_atr",
  quantitative_research: "mean_reversion_z",
  cross_asset: "momentum_roc",
  equities_fundamentals: "mean_reversion_z",
  macroeconomics: "momentum_roc",
  foreign_exchange: "trend_sma",
  commodities: "trend_sma",
  fixed_income: "mean_reversion_z",
  crypto_markets: "trend_sma",
  news_intelligence: "momentum_roc",
  event_analysis: "breakout_nbar",
  portfolio_analytics: "mean_reversion_z",
  data_quality: "volatility_atr",
  risk_analytics: "volatility_atr",
  pattern_recognition: "chart_pattern",
  research_validation: "mean_reversion_z",
  market_regimes: "volatility_atr",
};

/** Parse worker_123 style ids to the numeric index used for parameters. */
export function workerNumericId(id: string): number {
  const numeric = Number.parseInt(id.replace(/^worker_/, ""), 10);
  return Number.isFinite(numeric) && numeric > 0 ? numeric : 1;
}

export function strategyForAgent(worker: StrategySource, numericId: number): BacktestParams {
  const family: StrategyFamily =
    (worker.specialty != null ? SPECIALTY_FAMILY[worker.specialty] : undefined) ??
    (worker.department != null ? DEPARTMENT_FAMILY[worker.department] : undefined) ??
    "trend_sma";
  const seed = numericId;
  switch (family) {
    case "trend_sma": {
      const fast = 10 + (seed % 11);          // 10..20
      const slow = fast + 10 + (seed % 11);   // fast+10..fast+20
      return { family, fast, slow };
    }
    case "momentum_roc":
      return { family, window: 9 + (seed % 12) }; // 9..20
    case "mean_reversion_z": {
      const window = 20 + (seed % 21);            // 20..40
      const threshold = 1.5 + (seed % 5) * 0.25;  // 1.5..2.5
      return { family, window, threshold };
    }
    case "breakout_nbar":
      return { family, window: 15 + (seed % 11) }; // 15..25
    case "volatility_atr": {
      const window = 14 + (seed % 7);           // 14..20
      const threshold = 0.8 + (seed % 5) * 0.1; // 0.8..1.2
      return { family, window, threshold };
    }
    case "chart_pattern": {
      const kinds: PatternKind[] = [
        "double_top",
        "double_bottom",
        "ascending_triangle",
        "descending_triangle",
        "symmetrical_triangle",
        "flag",
        "head_and_shoulders",
      ];
      return { family, pattern: kinds[seed % kinds.length], window: 60 + (seed % 60) };
    }
  }
}

/** Compact deterministic label, e.g. trend_sma20_50 — used in UI + audit lines. */
export function strategyLabel(params: BacktestParams): string {
  switch (params.family) {
    case "trend_sma":
      return `trend_sma${params.fast ?? 20}_${params.slow ?? 50}`;
    case "momentum_roc":
      return `momentum_roc${params.window ?? 12}`;
    case "mean_reversion_z":
      return `zscore${params.window ?? 20}_${params.threshold ?? 2}`;
    case "breakout_nbar":
          return `breakout_nbar${params.window ?? 20}`;
        case "chart_pattern":
          return `pattern_${params.pattern ?? "any"}`;
    case "volatility_atr":
      return `atr${params.window ?? 14}_x${params.threshold ?? 1}`;
  }
}

/** Provenance pill text shared by every backtest surface. */
export function backtestProvenance(costs: CostModel = DEFAULT_COSTS): string {
  return `backtest · hypothetical · verified bars · fees ${costs.feeBps}bps/slippage ${costs.slippageBps}bp`;
}
