/**
 * Keyless readings that actually work from this host, fetched server-side
 * (browser fetches hit CORS walls on these hosts).
 *
 * - USDINR: Frankfurter (ECB reference rates, follows redirect)
 * - BTC/ETH in INR: CoinGecko simple price
 * - Latest BTCUSDT 1m candle: Binance public klines
 *
 * Research/reference readings only — no order routing, no execution.
 */
export type KeylessReadings = {
  generatedAt: string;
  usdinr: number | null;
  btcInr: number | null;
  ethInr: number | null;
  btc1m: { open: number; high: number; low: number; close: number; time: string } | null;
  errors: string[];
};

const JSON_TIMEOUT = 5000;

async function getJson(url: string, signal: AbortSignal): Promise<unknown> {
  const response = await fetch(url, { signal, headers: { accept: "application/json" } });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

export async function fetchKeylessReads(signal?: AbortSignal): Promise<KeylessReadings> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), JSON_TIMEOUT);
  const external = signal;
  const onExternalAbort = () => controller.abort();
  external?.addEventListener("abort", onExternalAbort, { once: true });

  const errors: string[] = [];
  const read = async <T,>(label: string, fn: (sig: AbortSignal) => Promise<T>): Promise<T | null> => {
    try {
      return await fn(controller.signal);
    } catch (error) {
      errors.push(`${label}: ${error instanceof Error ? error.message : "failed"}`);
      return null;
    }
  };

  const usdInr = await read("frankfurter", (sig) =>
    getJson("https://api.frankfurter.app/latest?from=USD&to=INR", sig).then((payload) => {
      const rates = (payload as { rates?: Record<string, number> } | null)?.rates;
      return rates?.INR ?? null;
    }),
  );

  const crypto = await read("coingecko", (sig) =>
    getJson("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum&vs_currencies=inr", sig).then((payload) => payload as Record<string, { inr?: number }> | null),
  );

  const klines = await read("binance-klines", (sig) =>
    getJson("https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=2", sig).then((payload) => payload as Array<Array<string | number>> | null),
  );

  const lastKlines = Array.isArray(klines) && klines.length > 0 ? (klines[klines.length - 1] ?? null) : null;
  const candle = lastKlines
    ? {
        open: Number(lastKlines[1]),
        high: Number(lastKlines[2]),
        low: Number(lastKlines[3]),
        close: Number(lastKlines[4]),
        time: new Date(Number(lastKlines[0])).toISOString(),
      }
    : null;

  clearTimeout(timer);
  external?.removeEventListener("abort", onExternalAbort);
  return {
    generatedAt: new Date().toISOString(),
    usdinr: usdInr,
    btcInr: crypto?.bitcoin?.inr ?? null,
    ethInr: crypto?.ethereum?.inr ?? null,
    btc1m: candle,
    errors,
  };
}
