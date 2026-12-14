import { CRYPTO_SPECS } from "../../../lib/directQuotes";
import type { NormalizedBookLevel, NormalizedMicrostructure, NormalizedTrade } from "../../../lib/api/types";

export const dynamic = "force-dynamic";

const HOST = "https://data-api.binance.vision";
const TIMEOUT_MS = 8_000;

function finite(value: unknown): number | null {
  const n = typeof value === "string" ? Number(value) : value;
  return typeof n === "number" && Number.isFinite(n) && n >= 0 ? n : null;
}

async function fetchJson(path: string, signal: AbortSignal): Promise<unknown> {
  const response = await fetch(`${HOST}${path}`, {
    headers: { Accept: "application/json", "User-Agent": "MARKET-MIND-AI terminal research bridge/1.0" },
    cache: "no-store",
    redirect: "error",
    signal,
  });
  if (!response.ok) throw new Error(`provider HTTP ${response.status}`);
  return response.json();
}

function bookLevels(rows: unknown): NormalizedBookLevel[] {
  if (!Array.isArray(rows)) return [];
  let total = 0;
  const levels: NormalizedBookLevel[] = [];
  for (const row of rows.slice(0, 12)) {
    if (!Array.isArray(row) || row.length < 2) continue;
    const price = finite(row[0]);
    const quantity = finite(row[1]);
    if (price === null || quantity === null || price <= 0 || quantity <= 0) continue;
    total += quantity;
    levels.push({ price, quantity, total });
  }
  return levels;
}

function trades(rows: unknown): NormalizedTrade[] {
  if (!Array.isArray(rows)) return [];
  return rows.slice(0, 20).flatMap((row) => {
    const r = row as Record<string, unknown>;
    const id = finite(r.id);
    const price = finite(r.price);
    const quantity = finite(r.qty);
    const time = finite(r.time);
    if (id === null || price === null || price <= 0 || quantity === null || time === null) return [];
    return [{
      id: Math.floor(id),
      price,
      quantity,
      time: new Date(time).toISOString(),
      // Binance isBuyerMaker=true means the buyer supplied liquidity (sell-side aggressor).
      side: r.isBuyerMaker === true ? "sell" : "buy",
    }];
  });
}

/** Keyless L2 order book + Time & Sales from Binance public REST. */
export async function GET(request: Request) {
  const raw = new URL(request.url).searchParams.get("symbol") ?? "BTCUSD";
  const display = raw.toUpperCase();
  const spec = CRYPTO_SPECS.find((item) => item.display === display);
  if (!spec) {
    return Response.json(
      { available: false, detail: "Unsupported microstructure symbol", symbol: display },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const [depth, tape] = await Promise.all([
      fetchJson(`/api/v3/depth?symbol=${spec.provider}&limit=20`, controller.signal),
      fetchJson(`/api/v3/trades?symbol=${spec.provider}&limit=30`, controller.signal),
    ]);
    const book = depth as { bids?: unknown; asks?: unknown };
    const bids = bookLevels(book.bids);
    const asks = bookLevels(book.asks);
    const bestBid = bids[0]?.price ?? null;
    const bestAsk = asks[0]?.price ?? null;
    const payload: NormalizedMicrostructure = {
      symbol: display,
      bids,
      asks,
      trades: trades(tape),
      spread: bestBid !== null && bestAsk !== null ? Number((bestAsk - bestBid).toFixed(8)) : null,
      mid: bestBid !== null && bestAsk !== null ? Number(((bestBid + bestAsk) / 2).toFixed(8)) : null,
      source: "binance-public-l2",
    };
    const hasData = bids.length > 0 && asks.length > 0 && payload.trades.length > 0;
    return Response.json(
      { ...payload, available: hasData, detail: hasData ? null : "Provider returned no usable book/trades" },
      { status: 200, headers: { "Cache-Control": "no-store" } },
    );
  } catch (error) {
    return Response.json(
      {
        available: false,
        symbol: display,
        detail: error instanceof Error && error.name === "AbortError" ? "Provider timed out" : "Provider unavailable",
        bids: [], asks: [], trades: [], spread: null, mid: null,
        source: "binance-public-l2",
      },
      { status: 200, headers: { "Cache-Control": "no-store" } },
    );
  } finally {
    clearTimeout(timer);
  }
}
