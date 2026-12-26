/**
 * Regression tests: footprint / delta-ladder cluster math.
 * Pure-function checks for bucketing, aggressor split, per-bucket delta,
 * running CVD, POC and stacked-imbalance (3x diagonal) detection.
 */
import test from "node:test";
import assert from "node:assert/strict";

const { buildFootprint, inferAggressorSide, FOOTPRINT_IMBALANCE_RATIO } =
  await import("../src/lib/footprint.ts");

const T0 = Date.UTC(2026, 0, 5, 0, 0, 0);
const FIFTEEN_MIN = 15 * 60 * 1000;

const TRADES = [
  { timeMs: T0 + 10_000, price: 100.10, quantity: 2, side: "buy" },
  { timeMs: T0 + 20_000, price: 100.10, quantity: 1, side: "sell" },
  { timeMs: T0 + 30_000, price: 100.05, quantity: 4, side: "sell" },
  { timeMs: T0 + FIFTEEN_MIN + 10_000, price: 100.20, quantity: 5, side: "buy" },
  { timeMs: T0 + FIFTEEN_MIN + 20_000, price: 100.25, quantity: 6, side: "buy" },
];

test("buckets trades into 15-minute time buckets", () => {
  const analysis = buildFootprint(TRADES, { bucketMs: FIFTEEN_MIN, priceDecimals: 2 });
  assert.equal(analysis.buckets.length, 2);
  assert.equal(analysis.buckets[0].startMs, T0);
  assert.equal(analysis.buckets[0].endMs, T0 + FIFTEEN_MIN);
  assert.equal(analysis.buckets[1].startMs, T0 + FIFTEEN_MIN);
  assert.equal(analysis.buckets[0].tradeCount, 3);
  assert.equal(analysis.buckets[1].tradeCount, 2);
  assert.equal(analysis.tradeCount, 5);
});

test("groups volume by price level and splits by aggressor", () => {
  const analysis = buildFootprint(TRADES, { bucketMs: FIFTEEN_MIN, priceDecimals: 2 });
  const first = analysis.buckets[0];
  // Highest price first.
  assert.deepEqual(first.cells.map((cell) => cell.price), [100.10, 100.05]);
  const level10010 = first.cells[0];
  assert.equal(level10010.buyVolume, 2);
  assert.equal(level10010.sellVolume, 1);
  assert.equal(first.buyVolume, 2);
  assert.equal(first.sellVolume, 5);
  // 2 buys vs 1 sell -> 2 < 3x1, not stacked.
  assert.equal(first.cells[0].stacked, false);
  // One-sided cell (sell only) is stacked.
  assert.equal(first.cells[1].stacked, true);
  assert.equal(FOOTPRINT_IMBALANCE_RATIO, 3);
});

test("per-bucket delta equals buy volume minus sell volume", () => {
  const analysis = buildFootprint(TRADES, { bucketMs: FIFTEEN_MIN, priceDecimals: 2 });
  assert.equal(analysis.buckets[0].delta, 2 - 5);
  assert.equal(analysis.buckets[1].delta, 11 - 0);
  assert.equal(analysis.totalDelta, 8);
});

test("CVD is the running total of bucket deltas in time order", () => {
  const analysis = buildFootprint(TRADES, { bucketMs: FIFTEEN_MIN, priceDecimals: 2 });
  assert.deepEqual(analysis.cvd, [-3, 8]);
  assert.equal(analysis.cvd.length, analysis.buckets.length);
});

test("POC is the price level with the highest session volume", () => {
  const analysis = buildFootprint(TRADES, { bucketMs: FIFTEEN_MIN, priceDecimals: 2 });
  // Level volumes: 100.10 -> 3, 100.05 -> 4, 100.20 -> 5, 100.25 -> 6.
  assert.equal(analysis.pocPrice, 100.25);
  assert.equal(analysis.pocVolume, 6);
});

test("stacked imbalance flags one side >= 3x the other", () => {
  const trades = [
    { timeMs: T0, price: 100.00, quantity: 3, side: "buy" },
    { timeMs: T0, price: 100.00, quantity: 1, side: "sell" }, // exactly 3x -> stacked
  ];
  const exactly = buildFootprint(trades, { bucketMs: FIFTEEN_MIN, priceDecimals: 2 });
  assert.equal(exactly.buckets[0].cells[0].stacked, true);

  const below = buildFootprint(
    [
      { timeMs: T0, price: 100.00, quantity: 2.9, side: "buy" },
      { timeMs: T0, price: 100.00, quantity: 1, side: "sell" },
    ],
    { bucketMs: FIFTEEN_MIN, priceDecimals: 2 },
  );
  assert.equal(below.buckets[0].cells[0].stacked, false);
});

test("aggressor side is inferred from trade price vs ladder mid when missing", () => {
  assert.equal(inferAggressorSide(100.10, 100.00), "buy");
  assert.equal(inferAggressorSide(99.90, 100.00), "sell");
  assert.equal(inferAggressorSide(100.00, 100.00), null);
  assert.equal(inferAggressorSide(100.00, null), null);

  const trades = [
    { timeMs: T0, price: 100.10, quantity: 1, side: null },
    { timeMs: T0, price: 99.90, quantity: 2, side: null },
    { timeMs: T0, price: 100.00, quantity: 7, side: null },
  ];
  const analysis = buildFootprint(trades, { bucketMs: FIFTEEN_MIN, mid: 100.00, priceDecimals: 2 });
  assert.equal(analysis.buckets[0].buyVolume, 1);
  assert.equal(analysis.buckets[0].sellVolume, 2);
  // The at-mid print stays unclassified — never attributed to a side.
  assert.equal(analysis.buckets[0].unclassifiedVolume, 7);
  assert.equal(analysis.buckets[0].cells.find((cell) => cell.price === 100.1).unclassifiedVolume, 0);
  assert.equal(analysis.buckets[0].cells.find((cell) => cell.price === 99.9).unclassifiedVolume, 0);
  assert.equal(analysis.buckets[0].cells.find((cell) => cell.price === 100).unclassifiedVolume, 7);
  assert.equal(analysis.unclassifiedVolume, 7);
  assert.equal(analysis.buckets[0].delta, -1);
});

test("no trades -> empty honest analysis, never zeros dressed as data", () => {
  const analysis = buildFootprint([], { bucketMs: FIFTEEN_MIN });
  assert.equal(analysis.buckets.length, 0);
  assert.equal(analysis.cvd.length, 0);
  assert.equal(analysis.pocPrice, null);
  assert.equal(analysis.totalVolume, 0);
  assert.equal(analysis.tradeCount, 0);
});


test("unclassified volume remains visible per price level and is excluded from directional totals", () => {
  const analysis = buildFootprint([
    { timeMs: T0, price: 101.00, quantity: 4, side: null },
    { timeMs: T0 + 1, price: 101.00, quantity: 3, side: "buy" },
  ], { bucketMs: FIFTEEN_MIN, mid: null, priceDecimals: 2 });
  const cell = analysis.buckets[0].cells[0];
  assert.equal(cell.buyVolume, 3);
  assert.equal(cell.sellVolume, 0);
  assert.equal(cell.unclassifiedVolume, 4);
  assert.equal(analysis.buckets[0].totalVolume, 3);
  assert.equal(analysis.buckets[0].unclassifiedVolume, 4);
});

test("bucket boundaries are half-open and price rounding is deterministic", () => {
  const analysis = buildFootprint([
    { timeMs: T0 + FIFTEEN_MIN - 1, price: 10.004, quantity: 1, side: "buy" },
    { timeMs: T0 + FIFTEEN_MIN, price: 10.005, quantity: 2, side: "sell" },
  ], { bucketMs: FIFTEEN_MIN, priceDecimals: 2 });
  assert.equal(analysis.buckets.length, 2);
  assert.equal(analysis.buckets[0].startMs, T0);
  assert.equal(analysis.buckets[1].startMs, T0 + FIFTEEN_MIN);
  assert.equal(analysis.buckets[0].cells[0].price, 10);
  assert.equal(analysis.buckets[1].cells[0].price, 10.01);
});

test("invalid prints are ignored without contaminating totals", () => {
  const analysis = buildFootprint([
    { timeMs: T0, price: 100, quantity: 2, side: "buy" },
    { timeMs: Number.NaN, price: 100, quantity: 99, side: "buy" },
    { timeMs: T0, price: -1, quantity: 99, side: "sell" },
    { timeMs: T0, price: 100, quantity: 0, side: "sell" },
    { timeMs: T0, price: 100, quantity: Number.POSITIVE_INFINITY, side: "sell" },
  ], { bucketMs: FIFTEEN_MIN });
  assert.equal(analysis.tradeCount, 1);
  assert.equal(analysis.totalBuyVolume, 2);
  assert.equal(analysis.totalSellVolume, 0);
  assert.equal(analysis.totalVolume, 2);
});
