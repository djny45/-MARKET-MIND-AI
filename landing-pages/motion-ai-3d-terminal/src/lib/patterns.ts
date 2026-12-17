/**
 * Chart-pattern detection over verified bars (heuristic, descriptive).
 *
 * Detects the classic reference patterns: double top/bottom, ascending,
 * descending and symmetrical triangles, flags/pennants, and head & shoulders
 * (simplified). Confidence is a heuristic score from geometry (how close the
 * swing points are, how clean the boundaries are) — never a probability of
 * profit. Output is descriptive; it is not an order and not a signal by itself.
 */
import type { BacktestBar } from "./backtest";

export type PatternKind =
  | "double_top"
  | "double_bottom"
  | "ascending_triangle"
  | "descending_triangle"
  | "symmetrical_triangle"
  | "flag"
  | "pennant"
  | "head_and_shoulders"
  | "inverse_head_and_shoulders";

export type ChartPattern = {
  kind: PatternKind;
  confidence: number;
  anchor: number;
  upper?: number;
  lower?: number;
  windowBars: number;
  description: string;
};

type Swing = { index: number; price: number; kind: "high" | "low" };

function swings(bars: BacktestBar[], span = 2): Swing[] {
  const out: Swing[] = [];
  for (let i = span; i < bars.length - span; i += 1) {
    const window = bars.slice(i - span, i + span + 1);
    const high = Math.max(...window.map((b) => b.high));
    const low = Math.min(...window.map((b) => b.low));
    if (bars[i]!.high === high) out.push({ index: i, price: bars[i]!.high, kind: "high" });
    if (bars[i]!.low === low) out.push({ index: i, price: bars[i]!.low, kind: "low" });
  }
  return out;
}

function near(a: number, b: number, tolerance: number): boolean {
  return Math.abs(a - b) <= tolerance;
}

/** Heuristic detectors over the last `window` bars. */
export function detectChartPatterns(bars: BacktestBar[], window = 120, maxPatterns = 6): ChartPattern[] {
  if (bars.length < 40) return [];
  const slice = bars.slice(-window);
  const found: ChartPattern[] = [];
  const sw = swings(slice, 2).filter((s) => s.index > 4 && s.index < slice.length - 5);

  const atr = (() => {
    let sum = 0;
    let count = 0;
    for (let i = Math.max(1, slice.length - 20); i < slice.length; i += 1) {
      const prev = slice[i - 1]!.close;
      sum += Math.max(slice[i]!.high - slice[i]!.low, Math.abs(slice[i]!.high - prev), Math.abs(slice[i]!.low - prev));
      count += 1;
    }
    return count > 0 ? sum / count : 0;
  })();

  // Double top / bottom: two similar swings with a intervening trough/peak.
  for (let i = 0; i < sw.length - 1; i += 1) {
    for (let j = i + 1; j < sw.length; j += 1) {
      const a = sw[i]!;
      const b = sw[j]!;
      if (a.kind !== b.kind) continue;
      const tol = Math.max(atr * 0.6, (a.price - slice[0]!.close) * 0 + a.price * 0.02);
      if (!near(a.price, b.price, tol)) continue;
      const between = sw.slice(i + 1, j);
      if (a.kind === "high") {
        const trough = between.find((s) => s.kind === "low");
        if (trough && trough.price < a.price - atr * 1.2) {
          found.push({
            kind: "double_top",
            confidence: 0.55 + 0.25 * (1 - Math.abs(a.price - b.price) / (tol || 1)),
            anchor: trough.price,
            upper: a.price,
            lower: trough.price,
            windowBars: slice.length,
            description: "Two similar highs with a intervening trough — potential reversal pattern.",
          });
        }
      } else {
        const peak = between.find((s) => s.kind === "high");
        if (peak && peak.price > a.price + atr * 1.2) {
          found.push({
            kind: "double_bottom",
            confidence: 0.55 + 0.25 * (1 - Math.abs(a.price - b.price) / (tol || 1)),
            anchor: peak.price,
            upper: peak.price,
            lower: a.price,
            windowBars: slice.length,
            description: "Two similar lows with a intervening peak — potential reversal pattern.",
          });
        }
      }
      if (found.length >= maxPatterns) return found;
    }
  }

  // Triangles: recent swing highs/lows converge or diverge.
  const highs = sw.filter((s) => s.kind === "high").slice(-8);
  const lows = sw.filter((s) => s.kind === "low").slice(-8);
  if (highs.length >= 3 && lows.length >= 3) {
    const hFirst = highs[0]!.price;
    const hLast = highs[highs.length - 1]!.price;
    const lFirst = lows[0]!.price;
    const lLast = lows[lows.length - 1]!.price;
    const tightening = hFirst - hLast + lFirst - lLast; // >0 converging
    if (tightening > 0 && lLast > lFirst && hLast <= hFirst) {
      found.push({
        kind: "ascending_triangle",
        confidence: 0.5 + Math.min(0.3, tightening / (Math.max(atr * 10, 1))),
        anchor: lLast,
        upper: hLast,
        lower: lLast,
        windowBars: slice.length,
        description: "Rising lows under a flat ceiling — breakout bias upward.",
      });
    } else if (tightening > 0 && hLast < hFirst && lLast >= lFirst) {
      found.push({
        kind: "descending_triangle",
        confidence: 0.5 + Math.min(0.3, tightening / (Math.max(atr * 10, 1))),
        anchor: hLast,
        upper: hLast,
        lower: lLast,
        windowBars: slice.length,
        description: "Falling highs over a flat floor — breakout bias downward.",
      });
    } else if (tightening > 0) {
      found.push({
        kind: "symmetrical_triangle",
        confidence: 0.45 + Math.min(0.3, tightening / (Math.max(atr * 10, 1))),
        anchor: (hLast + lLast) / 2,
        upper: hLast,
        lower: lLast,
        windowBars: slice.length,
        description: "Converging highs and lows — breakout either side.",
      });
    }
  }

  // Flags / pennants: impulse then tight consolidation.
  for (let i = slice.length - 25; i > 20; i -= 1) {
    const impulseHigh = Math.max(...slice.slice(i - 10, i).map((b) => b.high));
    const impulseLow = Math.min(...slice.slice(i - 10, i).map((b) => b.low));
    const range = impulseHigh - impulseLow;
    if (range < atr * 2) continue;
    const flagHigh = Math.max(...slice.slice(i, Math.min(slice.length, i + 20)).map((b) => b.high));
    const flagLow = Math.min(...slice.slice(i, Math.min(slice.length, i + 20)).map((b) => b.low));
    const flagRange = flagHigh - flagLow;
    if (flagRange < range / 3 && flagRange > 0) {
      found.push({
        kind: flagHigh > impulseHigh ? "flag" : "pennant",
        confidence: 0.5 + 0.25 * (1 - flagRange / range),
        anchor: flagLow,
        upper: flagHigh,
        lower: flagLow,
        windowBars: slice.length,
        description: "Tight consolidation after an impulse — continuation pattern.",
      });
      break;
    }
  }

  // Head & shoulders (simplified): two similar highs with a lower trough, then a lower high.
  for (let i = 0; i < sw.length - 2; i += 1) {
    const left = sw[i]!;
    const head = sw[i + 1]!;
    const right = sw[i + 2]!;
    if (left.kind !== "high" || head.kind !== "high" || right.kind !== "high") continue;
    if (!near(left.price, head.price, Math.max(atr, left.price * 0.03))) continue;
    if (right.price < head.price - atr * 0.8 && left.price > right.price) {
      found.push({
        kind: "head_and_shoulders",
        confidence: 0.5,
        anchor: right.price,
        upper: head.price,
        lower: right.price,
        windowBars: slice.length,
        description: "Three highs with a lower middle and lower right — potential reversal down.",
      });
    }
  }

  // Deduplicate by kind+anchor, sort by confidence, cap.
  const seen = new Set<string>();
  return found
    .filter((pattern) => {
      const key = `${pattern.kind}:${pattern.anchor.toFixed(2)}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .sort((a, b) => b.confidence - a.confidence)
    .slice(0, maxPatterns);
}
