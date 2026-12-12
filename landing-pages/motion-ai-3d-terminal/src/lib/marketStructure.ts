/**
 * Deterministic market-structure calculation — faithful TypeScript port of
 * backend/app/market_structure.py (`analyze_market_structure`).
 *
 * Used only as a fallback when the configured research backend is absent
 * or refuses POST (e.g. the legacy Worker returns 405): the calculation
 * is purely deterministic over caller-supplied candles, spends no
 * credential, and preserves the backend's confirmed-pivot-only policy.
 * Keep outputs byte-compatible with the Python implementation.
 */

export type MarketStructureResult = {
  method: string;
  swing_length: number;
  swings: Array<{ kind: string; index: number; confirmed_at: number; level: number }>;
  events: Array<{
    type: string;
    direction: string;
    bar_index: number;
    level: number;
    swing_index: number;
    confirmed_at: number;
  }>;
  fair_value_gaps: Array<{
    type: string;
    direction: string;
    bar_index: number;
    created_at: number;
    top: number;
    bottom: number;
  }>;
  latest_confirmed_trend: string;
  lookahead_policy: string;
  research_only: boolean;
  broker_execution: boolean;
  limitations: string[];
};

export function analyzeMarketStructure(
  high: number[],
  low: number[],
  close: number[],
  swingLength = 3,
): MarketStructureResult {
  if (!(high.length === low.length && low.length === close.length)) {
    throw new Error("high, low, and close must have equal lengths");
  }
  if (close.length < 3) {
    throw new Error("at least 3 bars are required");
  }
  for (let i = 0; i < close.length; i += 1) {
    const hi = high[i]!; const lo = low[i]!; const cl = close[i]!;
    if (![hi, lo, cl].every((v) => Number.isFinite(v))) {
      throw new Error(`OHLC values at index ${i} must be finite`);
    }
    if (lo <= 0 || hi <= 0 || cl <= 0 || hi < lo || !(lo <= cl && cl <= hi)) {
      throw new Error(`invalid OHLC envelope at index ${i}`);
    }
  }
  if (!Number.isInteger(swingLength) || swingLength < 1 || swingLength > 100) {
    throw new Error("swing_length must be an integer between 1 and 100");
  }
  const n = close.length;
  const swings: MarketStructureResult["swings"] = [];
  const confirmedByBar = new Map<number, MarketStructureResult["swings"]>();
  const confirm = (item: MarketStructureResult["swings"][number]) => {
    swings.push(item);
    const list = confirmedByBar.get(item.confirmed_at) ?? [];
    list.push(item);
    confirmedByBar.set(item.confirmed_at, list);
  };
  for (let pivot = swingLength; pivot < n - swingLength; pivot += 1) {
    const left = pivot - swingLength;
    const right = pivot + swingLength;
    const leftHighs = high.slice(left, pivot);
    const rightHighs = high.slice(pivot + 1, right + 1);
    if (high[pivot]! >= Math.max(...leftHighs) && high[pivot]! > Math.max(...rightHighs)) {
      confirm({ kind: "swing_high", index: pivot, confirmed_at: right, level: high[pivot]! });
    }
    const leftLows = low.slice(left, pivot);
    const rightLows = low.slice(pivot + 1, right + 1);
    if (low[pivot]! <= Math.min(...leftLows) && low[pivot]! < Math.min(...rightLows)) {
      confirm({ kind: "swing_low", index: pivot, confirmed_at: right, level: low[pivot]! });
    }
  }

  let latestHigh: MarketStructureResult["swings"][number] | null = null;
  let latestLow: MarketStructureResult["swings"][number] | null = null;
  const brokenHighs = new Set<number>();
  const brokenLows = new Set<number>();
  const events: MarketStructureResult["events"] = [];
  let trend = 0;
  for (let bar = 0; bar < n; bar += 1) {
    const confirmed = (confirmedByBar.get(bar) ?? []).slice().sort((a, b) => a.index - b.index);
    for (const item of confirmed) {
      if (item.kind === "swing_high") latestHigh = item;
      else latestLow = item;
    }
    if (latestHigh && !brokenHighs.has(latestHigh.index) && close[bar]! > latestHigh.level) {
      events.push({
        type: trend >= 0 ? "BOS" : "CHoCH",
        direction: "bullish",
        bar_index: bar,
        level: latestHigh.level,
        swing_index: latestHigh.index,
        confirmed_at: bar,
      });
      brokenHighs.add(latestHigh.index);
      trend = 1;
    }
    if (latestLow && !brokenLows.has(latestLow.index) && close[bar]! < latestLow.level) {
      events.push({
        type: trend <= 0 ? "BOS" : "CHoCH",
        direction: "bearish",
        bar_index: bar,
        level: latestLow.level,
        swing_index: latestLow.index,
        confirmed_at: bar,
      });
      brokenLows.add(latestLow.index);
      trend = -1;
    }
  }

  const fairValueGaps: MarketStructureResult["fair_value_gaps"] = [];
  for (let i = 2; i < n; i += 1) {
    if (low[i]! > high[i - 2]!) {
      fairValueGaps.push({
        type: "fair_value_gap", direction: "bullish", bar_index: i, created_at: i,
        top: low[i]!, bottom: high[i - 2]!,
      });
    } else if (high[i]! < low[i - 2]!) {
      fairValueGaps.push({
        type: "fair_value_gap", direction: "bearish", bar_index: i, created_at: i,
        top: low[i - 2]!, bottom: high[i]!,
      });
    }
  }

  return {
    method: "market_structure_confirmed_pivots_v1",
    swing_length: swingLength,
    swings: swings.slice().sort((a, b) => a.confirmed_at - b.confirmed_at || a.index - b.index || (a.kind < b.kind ? -1 : 1)),
    events,
    fair_value_gaps: fairValueGaps,
    latest_confirmed_trend: trend === 1 ? "bullish" : trend === -1 ? "bearish" : "unknown",
    lookahead_policy: "confirmed_pivots_only",
    research_only: true,
    broker_execution: false,
    limitations: [
      "Swing levels are only emitted after the right-side confirmation window closes.",
      "BOS and CHoCH are descriptive close-based events, not forecasts.",
      "FVG detection is a simple three-bar OHLC gap definition and does not establish institutional order flow.",
    ],
  };
}
