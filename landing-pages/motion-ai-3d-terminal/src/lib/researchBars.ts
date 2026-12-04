/**
 * Server-side, read-only bridge to the FastAPI historical OHLCV research route.
 *
 * Provider bars remain HISTORICAL. The bridge never re-labels a historical
 * observation as LIVE and never exposes the backend token to the browser.
 */

export type ResearchBar = {
  symbol: string;
  interval: string;
  timestamp: string;
  retrievedAt: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source: string;
  status: string;
};

export type ResearchBarsResult = {
  enabled: boolean;
  available: boolean;
  dataOrigin: "backend-historical-research";
  bars: ResearchBar[];
  asOf: string | null;
  freshnessMinutes: number | null;
  stale: boolean;
  detail: string;
};

const DEFAULT_SYMBOLS = ["BTCUSD", "ETHUSD", "SOLUSD", "BNBUSD"];
const ALLOWED_INTERVALS = new Set(["15m", "1h", "4h", "1d"]);
const MAX_ROWS_PER_SYMBOL = 500;

type BackendHistory = {
  symbol?: string;
  interval?: string;
  available?: boolean;
  bars?: Array<{
    timestamp?: string;
    open?: number;
    high?: number;
    low?: number;
    close?: number;
    volume?: number;
    status?: string;
    source?: string;
    retrieved_at?: string;
  }>;
  source?: string | null;
  sources?: string[];
  status?: string | null;
  statuses?: string[];
  retrieved_at?: string | null;
  data_note?: string;
};

function unavailable(detail: string): ResearchBarsResult {
  return {
    enabled: false,
    available: false,
    dataOrigin: "backend-historical-research",
    bars: [],
    asOf: null,
    freshnessMinutes: null,
    stale: false,
    detail,
  };
}

function parseSymbols(value: string | null): string[] {
  const requested = (value ?? DEFAULT_SYMBOLS.join(","))
    .split(",")
    .map((symbol) => symbol.trim().toUpperCase())
    .filter((symbol) => /^[A-Z0-9/]{3,20}$/.test(symbol));
  return [...new Set(requested)].slice(0, 12);
}

function isValidBar(bar: BackendHistory["bars"] extends Array<infer T> | undefined ? T : never): boolean {
  if (!bar || typeof bar.timestamp !== "string" || !Number.isFinite(Date.parse(bar.timestamp))) return false;
  if (typeof bar.retrieved_at !== "string" || !Number.isFinite(Date.parse(bar.retrieved_at))) return false;
  const values = [bar.open, bar.high, bar.low, bar.close, bar.volume];
  if (!values.every((value) => typeof value === "number" && Number.isFinite(value))) return false;
  if ((bar.low ?? 0) <= 0 || (bar.volume ?? -1) < 0) return false;
  if ((bar.high ?? 0) < Math.max(bar.open ?? 0, bar.low ?? 0, bar.close ?? 0)) return false;
  if ((bar.low ?? 0) > Math.min(bar.open ?? 0, bar.high ?? 0, bar.close ?? 0)) return false;
  if (typeof bar.source !== "string" || !bar.source.trim()) return false;
  if (bar.status !== "historical") return false;
  return true;
}

export async function readResearchBars(
  requestedSymbols: string[],
  interval = "15m",
  refresh = false,
): Promise<ResearchBarsResult> {
  // Keep the skill-catalog Worker and FastAPI history service as separate origins.
  const base = process.env.MARKET_MIND_HISTORY_API_URL?.replace(/\/$/, "");
  if (!base) return unavailable("MARKET_MIND_HISTORY_API_URL is not configured.");
  if (!ALLOWED_INTERVALS.has(interval)) return unavailable("Unsupported research-bar interval.");

  const token = process.env.MARKET_MIND_API_TOKEN?.trim();
  const headers: Record<string, string> = { Accept: "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 20000);
  try {
    const symbols = [...new Set(requestedSymbols)]
      .filter((symbol) => /^[A-Z0-9/]{3,20}$/.test(symbol))
      .slice(0, 12);
    if (!symbols.length) return unavailable("No valid symbols were requested.");

    const results = await Promise.all(symbols.map(async (symbol) => {
      const url = new URL("/api/terminal/research-bars", base);
      url.searchParams.set("symbol", symbol);
      const marketGroup =
        /^(BTC|ETH|SOL|BNB)(USD|USDT)$/.test(symbol) ? "crypto" :
        /^(EUR|GBP|USD|JPY|AUD|CAD|CHF|NZD)[A-Z]{3}$/.test(symbol) ? "forex" :
        /^(NIFTY50|NIFTYBANK|SENSEX|RELIANCE|TCS|INFY|HDFCBANK|ICICIBANK)$/.test(symbol) ? "india" :
        "us";
      url.searchParams.set("market_group", marketGroup);
      url.searchParams.set("interval", interval);
      url.searchParams.set("limit", String(MAX_ROWS_PER_SYMBOL));
      const response = await fetch(url, {
        // Normal polling is read-only. Provider ingestion is an explicit POST.
        method: refresh ? "POST" : "GET",
        headers,
        cache: "no-store",
        signal: controller.signal,
      });
      const payload = await response.json().catch(() => null) as BackendHistory | null;
      if (!response.ok || !payload || !Array.isArray(payload.bars)) {
        const detail = typeof (payload as {detail?: unknown} | null)?.detail === "string"
          ? (payload as {detail: string}).detail
          : typeof (payload as {error?: unknown} | null)?.error === "string"
            ? (payload as {error: string}).error
            : `Historical API returned HTTP ${response.status}`;
        throw new Error(`${symbol}: ${detail}`);
      }
      return payload;
    }));

    const bars: ResearchBar[] = [];
    const seriesMeta: Array<{source: string; status: string; retrievedAt: string}> = [];
    for (const payload of results) {
      const symbol = String(payload.symbol ?? "").toUpperCase();
      const series = (payload.bars ?? [])
        .filter(isValidBar)
        .slice(-MAX_ROWS_PER_SYMBOL);
      for (const bar of series) {
        bars.push({
          symbol,
          interval: payload.interval ?? interval,
          timestamp: bar.timestamp!,
          retrievedAt: bar.retrieved_at!,
          open: bar.open!,
          high: bar.high!,
          low: bar.low!,
          close: bar.close!,
          volume: bar.volume!,
          source: bar.source!,
          status: bar.status!,
        });
      }
      const source = payload.source;
      const retrievedAt = payload.retrieved_at;
      if (source && retrievedAt) {
        seriesMeta.push({source, status: payload.status ?? "historical", retrievedAt});
      }
    }
    if (!bars.length) return unavailable("No stored historical OHLCV bars were returned by the backend.");

    const sorted = bars.sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
    const newest = sorted.reduce((current, bar) =>
      Date.parse(bar.retrievedAt) > Date.parse(current.retrievedAt) ? bar : current
    );
    const freshnessMinutes = Math.max(0, Math.round(
      (Date.now() - Date.parse(newest.retrievedAt)) / 60000,
    ));
    return {
      enabled: true,
      available: true,
      dataOrigin: "backend-historical-research",
      bars: sorted,
      asOf: newest.retrievedAt,
      freshnessMinutes,
      stale: freshnessMinutes > 60,
      detail: "Historical provider observations only; not guaranteed current or execution-grade. Per-bar source and retrieval time are retained.",
    };
  } catch (error) {
    const detail = error instanceof Error && error.name === "AbortError"
      ? "Historical API request timed out."
      : error instanceof Error ? error.message : "Historical API is unavailable.";
    return unavailable(detail);
  } finally {
    clearTimeout(timer);
  }
}

export { parseSymbols };
