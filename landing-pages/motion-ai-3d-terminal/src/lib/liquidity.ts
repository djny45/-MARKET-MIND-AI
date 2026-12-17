/**
 * Liquidity features from the public L2 book (descriptive, not a signal).
 * Used as a gate on agent reads: an illiquid or very wide book suppresses
 * signals rather than letting them fire on thin depth.
 */
import type { NormalizedMicrostructure } from "./api/types";

export type LiquidityFeatures = {
  spread: number | null;
  imbalance: number | null; // (bidQty - askQty) / (bidQty + askQty), -1..1
  depthRatio: number | null; // bid depth / ask depth
  levelCount: number;
};

const MAX_SPREAD = 0.0025; // 25 bps

export function computeLiquidityFromBook(
  book: Pick<NormalizedMicrostructure, "bids" | "asks" | "spread" | "mid"> | null | undefined,
  maxSpread: number = MAX_SPREAD,
): { features: LiquidityFeatures; blocked: boolean; reason: string | null } {
  if (!book || (book.bids.length === 0 && book.asks.length === 0)) {
    return { features: { spread: null, imbalance: null, depthRatio: null, levelCount: 0 }, blocked: false, reason: null };
  }
  const bidQty = book.bids.reduce((acc, level) => acc + level.quantity, 0);
  const askQty = book.asks.reduce((acc, level) => acc + level.quantity, 0);
  const total = bidQty + askQty;
  const imbalance = total > 0 ? (bidQty - askQty) / total : null;
  const depthRatio = askQty > 0 ? bidQty / askQty : null;
  const features: LiquidityFeatures = {
    spread: book.spread ?? null,
    imbalance,
    depthRatio,
    levelCount: book.bids.length + book.asks.length,
  };
  const spread = book.spread ?? null;
  if (spread !== null && spread > maxSpread) {
    return { features, blocked: true, reason: `spread ${spread.toFixed(5)} > ${maxSpread}` };
  }
  return { features, blocked: false, reason: null };
}
