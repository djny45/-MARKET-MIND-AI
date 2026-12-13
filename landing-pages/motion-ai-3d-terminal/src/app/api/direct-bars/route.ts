import { CRYPTO_SPECS, fetchDirectKlines } from "../../../lib/directQuotes";

export const dynamic = "force-dynamic";

const SYMBOLS = new Set(CRYPTO_SPECS.map((spec) => spec.display));
const INTERVALS = new Set(["15m", "1h", "4h", "1d"]);

/**
 * Keyless direct-provider chart bars (Binance public klines, server-side).
 * Fallback for the price chart when the D1 Worker history store is not
 * configured. Bars are historical observations labelled with their direct
 * source; failures return an explicit unavailable payload, never candles
 * invented locally.
 */
export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const symbol = (params.get("symbols") ?? params.get("symbol") ?? "BTCUSD").toUpperCase();
  const interval = params.get("interval") ?? "4h";
  if (!SYMBOLS.has(symbol)) {
    return Response.json(
      { available: false, detail: "Unsupported direct-chart symbol.", bars: [] },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }
  if (!INTERVALS.has(interval)) {
    return Response.json(
      { available: false, detail: "Unsupported direct-chart interval.", bars: [] },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }
  const bars = await fetchDirectKlines(symbol, interval);
  if (!bars.length) {
    return Response.json(
      { available: false, detail: "Direct provider returned no usable bars.", bars: [] },
      { status: 200, headers: { "Cache-Control": "no-store" } },
    );
  }
  return Response.json(
    { available: true, detail: null, bars },
    { status: 200, headers: { "Cache-Control": "no-store" } },
  );
}
