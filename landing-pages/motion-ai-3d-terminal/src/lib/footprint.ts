/**
 * Footprint / delta-ladder cluster math (pure, research-only).
 *
 * Groups real traded volume by price level inside time buckets, splits each
 * level by aggressor side, and derives the standard footprint statistics:
 * per-bucket delta, running CVD, POC and stacked-imbalance cells.
 *
 * Aggressor honesty: trades carry a side only when the provider's public
 * print attributes it (Binance isBuyerMaker) or when it can be inferred
 * from the print price vs the ladder mid. Volume without a resolvable side
 * is counted separately and NEVER attributed to either side.
 */

export type FootprintTrade = {
  /** Epoch ms of the public print. */
  timeMs: number;
  price: number;
  quantity: number;
  /** Provider-attributed aggressor side, or null when unknown. */
  side: "buy" | "sell" | null;
};

export type FootprintOptions = {
  /** Bucket width in ms (e.g. 15 minutes). */
  bucketMs: number;
  /** Ladder mid used to infer aggressor side when the print has none. */
  mid?: number | null;
  /** Price-level rounding (decimal places). */
  priceDecimals?: number;
};

export type FootprintCell = {
  price: number;
  buyVolume: number;
  sellVolume: number;
  /** Volume whose aggressor side could not be established. */
  unclassifiedVolume: number;
  /** One side is >= 3x the other ("3x diagonal" stack). */
  stacked: boolean;
};

export type FootprintBucket = {
  startMs: number;
  endMs: number;
  /** Highest price first. */
  cells: FootprintCell[];
  buyVolume: number;
  sellVolume: number;
  delta: number;
  totalVolume: number;
  unclassifiedVolume: number;
  tradeCount: number;
};

export type FootprintAnalysis = {
  buckets: FootprintBucket[];
  /** Running cumulative volume delta, one entry per bucket in time order. */
  cvd: number[];
  /** Point of control: price level with the highest session volume. */
  pocPrice: number | null;
  pocVolume: number;
  totalBuyVolume: number;
  totalSellVolume: number;
  totalDelta: number;
  totalVolume: number;
  unclassifiedVolume: number;
  tradeCount: number;
};

/** One side must be at least this multiple of the other to count as stacked. */
export const FOOTPRINT_IMBALANCE_RATIO = 3;

/**
 * Infer aggressor side from the print price vs the ladder mid: a print
 * above the mid lifted the offer (buy aggressor), below hit the bid (sell).
 * At the mid the aggressor is not resolvable -> null (counted unclassified).
 */
export function inferAggressorSide(price: number, mid: number | null): "buy" | "sell" | null {
  if (mid === null || !Number.isFinite(mid) || mid <= 0) return null;
  if (price > mid) return "buy";
  if (price < mid) return "sell";
  return null;
}

function levelPrice(price: number, decimals: number): number {
  return Number(price.toFixed(decimals));
}

function isStacked(buy: number, sell: number): boolean {
  if (buy > 0 && sell === 0) return true;
  if (sell > 0 && buy === 0) return true;
  if (buy > 0 && sell > 0) return buy >= FOOTPRINT_IMBALANCE_RATIO * sell || sell >= FOOTPRINT_IMBALANCE_RATIO * buy;
  return false;
}

export function buildFootprint(trades: FootprintTrade[], options: FootprintOptions): FootprintAnalysis {
  const bucketMs = Math.max(1, options.bucketMs);
  const decimals = Math.max(0, options.priceDecimals ?? 2);
  const mid = options.mid ?? null;

  // Bucket trades by floored time; within a bucket, accumulate per price
  // level, split by resolved aggressor side.
  const bucketsByStart = new Map<number, Map<number, FootprintCell & { unclassified: number }>>();
  const meta = new Map<number, { unclassified: number; tradeCount: number }>();

  for (const trade of trades) {
    if (
      !Number.isFinite(trade.timeMs) ||
      !Number.isFinite(trade.price) ||
      trade.price <= 0 ||
      !Number.isFinite(trade.quantity) ||
      trade.quantity <= 0
    ) {
      continue;
    }
    const start = Math.floor(trade.timeMs / bucketMs) * bucketMs;
    let cells = bucketsByStart.get(start);
    if (!cells) {
      cells = new Map();
      bucketsByStart.set(start, cells);
      meta.set(start, { unclassified: 0, tradeCount: 0 });
    }
    const info = meta.get(start)!;
    info.tradeCount += 1;
    const price = levelPrice(trade.price, decimals);
    let cell = cells.get(price);
    if (!cell) {
      cell = { price, buyVolume: 0, sellVolume: 0, unclassifiedVolume: 0, stacked: false, unclassified: 0 };
      cells.set(price, cell);
    }
    const side = trade.side ?? inferAggressorSide(trade.price, mid);
    if (side === "buy") cell.buyVolume += trade.quantity;
    else if (side === "sell") cell.sellVolume += trade.quantity;
    else {
      cell.unclassified += trade.quantity;
      info.unclassified += trade.quantity;
    }
  }

  const starts = [...bucketsByStart.keys()].sort((a, b) => a - b);
  const buckets: FootprintBucket[] = [];
  const cvd: number[] = [];
  let totalBuy = 0;
  let totalSell = 0;
  let totalUnclassified = 0;
  let totalTrades = 0;
  let runningDelta = 0;
  let pocPrice: number | null = null;
  let pocVolume = 0;
  // Level volumes across the whole session for POC.
  const sessionLevels = new Map<number, number>();

  for (const start of starts) {
    const cells = bucketsByStart.get(start)!;
    const info = meta.get(start)!;
    const bucketBuy = [...cells.values()].reduce((acc, cell) => acc + cell.buyVolume, 0);
    const bucketSell = [...cells.values()].reduce((acc, cell) => acc + cell.sellVolume, 0);
    const rendered: FootprintCell[] = [...cells.values()]
      .map((cell) => ({
        price: cell.price,
        buyVolume: cell.buyVolume,
        sellVolume: cell.sellVolume,
        unclassifiedVolume: cell.unclassified,
        stacked: isStacked(cell.buyVolume, cell.sellVolume),
      }))
      .sort((a, b) => b.price - a.price);
    for (const cell of rendered) {
      const levelVolume = cell.buyVolume + cell.sellVolume;
      sessionLevels.set(cell.price, (sessionLevels.get(cell.price) ?? 0) + levelVolume);
      if (levelVolume > pocVolume) {
        pocVolume = levelVolume;
        pocPrice = cell.price;
      }
    }
    const delta = bucketBuy - bucketSell;
    runningDelta += delta;
    cvd.push(runningDelta);
    totalBuy += bucketBuy;
    totalSell += bucketSell;
    totalUnclassified += info.unclassified;
    totalTrades += info.tradeCount;
    buckets.push({
      startMs: start,
      endMs: start + bucketMs,
      cells: rendered,
      buyVolume: bucketBuy,
      sellVolume: bucketSell,
      delta,
      totalVolume: bucketBuy + bucketSell,
      unclassifiedVolume: info.unclassified,
      tradeCount: info.tradeCount,
    });
  }

  return {
    buckets,
    cvd,
    pocPrice,
    pocVolume,
    totalBuyVolume: totalBuy,
    totalSellVolume: totalSell,
    totalDelta: totalBuy - totalSell,
    totalVolume: totalBuy + totalSell,
    unclassifiedVolume: totalUnclassified,
    tradeCount: totalTrades,
  };
}
