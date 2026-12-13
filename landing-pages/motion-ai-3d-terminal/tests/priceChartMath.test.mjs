/**
 * Regression tests for the flat price-chart math helpers.
 * Domain padding, window change %, and candle direction must be exact —
 * the chart renders only provider bars, never synthesized points.
 * Run with: npm test (Node >= 22.18 type-stripping).
 */
import test from "node:test";
import assert from "node:assert/strict";

const { chartDomain, windowChangePct, candleDirection, formatChartPrice } =
  await import("../src/lib/priceChartMath.ts");

const bar = (open, high, low, close, ts = "2026-12-12T00:00:00.000Z") =>
  ({ timestamp: ts, open, high, low, close, volume: 1 });

test("domain pads min/max and handles empty series", () => {
  assert.equal(chartDomain([]), null);
  const d = chartDomain([bar(100, 110, 90, 105), bar(105, 120, 100, 115)]);
  assert.ok(d.min < 90 && d.max > 120);
  assert.ok(d.max - d.min > 30);
});

test("flat series still yields a usable domain", () => {
  const d = chartDomain([bar(50, 50, 50, 50)]);
  assert.ok(d && d.max > d.min);
});

test("window change % uses first open to last close", () => {
  const bars = [bar(100, 110, 90, 105), bar(105, 120, 100, 110)];
  assert.equal(windowChangePct(bars), 10);
  assert.equal(windowChangePct([]), null);
  assert.equal(windowChangePct([bar(0, 1, 1, 1)]), null);
});

test("candle direction follows close vs open", () => {
  assert.equal(candleDirection(bar(100, 110, 90, 105)), "up");
  assert.equal(candleDirection(bar(105, 110, 90, 100)), "down");
  assert.equal(candleDirection(bar(100, 110, 90, 100)), "flat");
});

test("price formatting keeps tabular precision", () => {
  assert.equal(formatChartPrice(47932.27), "47,932.27");
  assert.equal(formatChartPrice(1.0791), "1.0791");
});
