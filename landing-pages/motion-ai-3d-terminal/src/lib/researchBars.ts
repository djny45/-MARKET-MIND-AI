/**
 * Server-side bridge to the authenticated FastAPI historical OHLCV research API.
 * Refresh is an explicit protected ingestion POST; ordinary reads are GET only.
 * Provider bars remain HISTORICAL and are never relabelled as LIVE.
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
const DEFAULT_INTERVAL = "15m";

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
  detail?: string;
  data_note?: string;
  ingestion?: {
    source?: string;
    status?: string;
    retrieved_at?: string;
    warnings?: string[];
  };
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

export function parseSymbols(value: string | null): string[] {
  const requested = (value ?? DEFAULT_SYMBOLS.join(","))
    .split(",")
    .map((symbol) => symbol.trim().toUpperCase())
    .filter((symbol) => /^[A-Z0-9/]{3,20}$/.test(symbol));
  return [...new Set(requested)].slice(0, 12);
}

function marketGroupFor(symbol: string): string {
  if (/^(BTC|ETH|SOL|BNB)(USD|USDT)$/.test(symbol)) return "crypto";
  if (/^(EUR|GBP|USD|JPY|AUD|CAD|CHF|NZD)[A-Z]{3}$/.test(symbol)) return "forex";
  if (/^(NIFTY50|NIFTYBANK|SENSEX|RELIANCE|TCS|INFY|HDFCBANK|ICICIBANK)$/.test(symbol)) return "india";
  return "us";
}

function isValidBar(bar: NonNullable<BackendHistory["bars"]>[number]): boolean {
  if (!bar || typeof bar.timestamp !== "string" || !Number.isFinite(Date.parse(bar.timestamp))) return false;
  if (typeof bar.retrieved_at !== "string" || !Number.isFinite(Date.parse(bar.retrieved_at))) return false;
  const values = [bar.open, bar.high, bar.low, bar.close, bar.volume];
  if (!values.every((value) => typeof value === "number" && Number.isFinite(value))) return false;
  if ((bar.low ?? 0) <= 0 || (bar.volume ?? -1) < 0) return false;
  if ((bar.high ?? 0) < Math.max(bar.open ?? 0, bar.low ?? 0, bar.close ?? 0)) return false;
  if ((bar.low ?? 0) > Math.min(bar.open ?? 0, bar.high ?? 0, bar.close ?? 0)) return false;
  if (typeof bar.source !== "string" || !bar.source.trim()) return false;
  // The research structure panel consumes historical candles only.
  if (bar.status !== "historical") return false;
  return true;
}

async function fetchHistory(
  base: string,
  symbol: string,
  interval: string,
  headers: Record<string, string>,
  signal: AbortSignal,
  refresh: boolean,
): Promise<BackendHistory> {
  const query = new URLSearchParams({
    symbol,
    interval,
    limit: String(MAX_ROWS_PER_SYMBOL),
  });
  if (refresh) query.set("market_group", marketGroupFor(symbol));

  const endpoint = refresh
    ? "/api/terminal/research-bars"
    : "/api/terminal/bars/history";
  const response = await fetch(`${base}${endpoint}?${query.toString()}`, {
    method: refresh ? "POST" : "GET",
    headers,
    cache: "no-store",
    signal,
  });
  const payload = await response.json().catch(() => null) as BackendHistory | null;
  if (!response.ok || !payload || !Array.isArray(payload.bars)) {
    const detail = typeof payload?.detail === "string"
      ? payload.detail
      : `Historical API returned HTTP ${response.status}`;
    throw new Error(`${symbol}: ${detail}`);
  }
  return payload;
}

export async function readResearchBars(
  requestedSymbols: string[],
  interval = DEFAULT_INTERVAL,
  refresh = false,
): Promise<ResearchBarsResult> {
  const base = process.env.MARKET_MIND_HISTORY_API_URL?.replace(/\/$/, "");
  if (!base) return unavailable("MARKET_MIND_HISTORY_API_URL is not configured.");
  try {
    const historyHost = new URL(base).hostname.toLowerCase();
    // This Cloudflare Worker has the D1-backed historical OHLCV routes.
    // Do not reject every workers.dev host: the previous blanket check
    // incorrectly treated this dedicated research API as the skills Worker.
    // Keep other workers.dev services blocked until explicitly configured.
    if (
      historyHost.endsWith(".workers.dev") &&
      historyHost !== "market-mind-research-api.market-mind-research.workers.dev"
    ) {
      return unavailable("MARKET_MIND_HISTORY_API_URL points to an unverified Cloudflare Worker. Configure the approved historical research API URL.");
    }
  } catch {
    return unavailable("MARKET_MIND_HISTORY_API_URL must be a valid HTTPS base URL.");
  }
  if (!base.startsWith("https://")) return unavailable("MARKET_MIND_HISTORY_API_URL must use HTTPS.");
  if (!ALLOWED_INTERVALS.has(interval)) return unavailable("Unsupported research-bar interval.");

  const token = process.env.MARKET_MIND_API_TOKEN?.trim();
  if (!token) {
    return unavailable("MARKET_MIND_API_TOKEN is not configured for the historical research API. Configure the matching encrypted preview secret before requesting stored bars.");
  }
  const headers: Record<string, string> = {
    Accept: "application/json",
    Authorization: `Bearer ${token}`,
  };

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 25000);
  try {
    const symbols = [...new Set(requestedSymbols)]
      .map((symbol) => symbol.trim().toUpperCase())
      .filter((symbol) => /^[A-Z0-9/]{3,20}$/.test(symbol))
      .slice(0, 12);
    if (!symbols.length) return unavailable("No valid symbols were requested.");

    const results = await Promise.all(symbols.map(async (symbol) => {
      let payload: BackendHistory;
      if (refresh) {
        try {
          payload = await fetchHistory(base, symbol, interval, headers, controller.signal, true);
        } catch (error) {
          // A provider denial (e.g. 451/403) must not be hidden by a stale
          // or synthetic sample. Fall back only to the stored history GET.
          const history = await fetchHistory(base, symbol, interval, headers, controller.signal, false);
          if (!Array.isArray(history.bars)) throw error;
          history.detail = error instanceof Error ? `${error.message}; stored history shown without refresh` : "Provider refresh failed; stored history shown without refresh.";
          payload = history;
        }
      } else {
        payload = await fetchHistory(base, symbol, interval, headers, controller.signal, false);
      }
      return payload;
    }));

    const bars: ResearchBar[] = [];
    const errors: string[] = [];
    for (let index = 0; index < results.length; index++) {
      const payload = results[index];
      const symbol = String(payload.symbol ?? symbols[index]).toUpperCase();
      if (payload.detail) errors.push(payload.detail);
      for (const bar of (payload.bars ?? []).filter(isValidBar).slice(-MAX_ROWS_PER_SYMBOL)) {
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
    }

    if (!bars.length) {
      return unavailable(errors[0] ?? "No stored historical OHLCV bars were returned by the backend.");
    }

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
      detail: errors.length
        ? `Stored historical observations loaded; refresh warning: ${errors.join("; ")}`
        : "Stored historical provider observations only; not guaranteed current or execution-grade. Per-bar source and retrieval time are retained.",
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
