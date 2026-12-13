/** Pure helpers for the flat price-chart panel (no DOM, unit-tested). */

export type ChartBar = {
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source?: string;
};

export function chartDomain(bars: ChartBar[]): { min: number; max: number } | null {
  if (!bars.length) return null;
  let min = Infinity;
  let max = -Infinity;
  for (const bar of bars) {
    if (bar.low < min) min = bar.low;
    if (bar.high > max) max = bar.high;
  }
  if (!Number.isFinite(min) || !Number.isFinite(max)) return null;
  if (max === min) { min *= 0.999; max *= 1.001; }
  const pad = (max - min) * 0.06;
  return { min: min - pad, max: max + pad };
}

/** Change of last close vs first open in the window, percent. */
export function windowChangePct(bars: ChartBar[]): number | null {
  if (!bars.length) return null;
  const first = bars[0]!.open;
  const last = bars[bars.length - 1]!.close;
  if (!first || first <= 0) return null;
  const pct = ((last - first) / first) * 100;
  return Number.isFinite(pct) ? pct : null;
}

export function candleDirection(bar: ChartBar): "up" | "down" | "flat" {
  if (bar.close > bar.open) return "up";
  if (bar.close < bar.open) return "down";
  return "flat";
}

export function formatChartPrice(value: number): string {
  return value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
}
