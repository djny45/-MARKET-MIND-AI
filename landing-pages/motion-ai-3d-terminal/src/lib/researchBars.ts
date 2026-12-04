/**
 * Server-side bridge to the Cloudflare D1 historical OHLCV API.
 * Reads are always GET; ingestion is an explicit POST operation.
 * This feed is historical research data, never LIVE or execution-grade.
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
  status: "historical";
};

export type ResearchBarsResult = {
  enabled: boolean;
  available: boolean;
  dataOrigin: "cloudflare-d1-historical-research";
  bars: ResearchBar[];
  asOf: string | null;
  freshnessMinutes: number | null;
  stale: boolean;
  detail: string;
};

type WorkerBar = {
  timestamp?: unknown;
  open?: unknown;
  high?: unknown;
  low?: unknown;
  close?: unknown;
  volume?: unknown;
  source?: unknown;
  status?: unknown;
  retrieved_at?: unknown;
};

type WorkerHistory = {
  symbol?: unknown;
  interval?: unknown;
  available?: unknown;
  count?: unknown;
  bars?: unknown;
  source?: unknown;
  status?: unknown;
  retrieved_at?: unknown;
  warning?: unknown;
  detail?: unknown;
  data_note?: unknown;
};

const DEFAULT_INTERVAL = "4h";
const ALLOWED_INTERVALS = new Set(["15m", "1h", "4h", "1d"]);
const MAX_ROWS_PER_SYMBOL = 500;
const APPROVED_WORKER_HOST = "market-mind-research-api.market-mind-research.workers.dev";
const DEFAULT_SYMBOLS = ["BTCUSD", "ETHUSD", "SOLUSD", "BNBUSD"];

function unavailable(detail: string): ResearchBarsResult {
  return {
    enabled: false,
    available: false,
    dataOrigin: "cloudflare-d1-historical-research",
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

function validBar(bar: WorkerBar): bar is WorkerBar & {
  timestamp: string;
  retrieved_at: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source: string;
  status: "historical";
} {
  if (typeof bar.timestamp !== "string" || !Number.isFinite(Date.parse(bar.timestamp))) return false;
  if (typeof bar.retrieved_at !== "string" || !Number.isFinite(Date.parse(bar.retrieved_at))) return false;
  const values = [bar.open, bar.high, bar.low, bar.close, bar.volume];
  if (!values.every((value) => typeof value === "number" && Number.isFinite(value))) return false;
  if ((bar.low as number) <= 0 || (bar.volume as number) < 0) return false;
  if ((bar.high as number) < Math.max(bar.open as number, bar.low as number, bar.close as number)) return false;
  if ((bar.low as number) > Math.min(bar.open as number, bar.high as number, bar.close as number)) return false;
  if (typeof bar.source !== "string" || !bar.source.trim()) return false;
  return bar.status === "historical";
}

function workerConfig(): { base: string; headers: Record<string, string> } | { error: string } {
  const raw = process.env.MARKET_MIND_HISTORY_API_URL?.trim();
  if (!raw) return { error: "MARKET_MIND_HISTORY_API_URL is not configured." };

  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    return { error: "MARKET_MIND_HISTORY_API_URL must be a valid HTTPS URL." };
  }
  if (parsed.protocol !== "https:" || parsed.hostname.toLowerCase() !== APPROVED_WORKER_HOST) {
    return { error: "Historical API URL must point to the approved Cloudflare research Worker over HTTPS." };
  }
  if (parsed.username || parsed.password || parsed.search || parsed.hash) {
    return { error: "Historical API URL must not contain credentials, query parameters, or a fragment." };
  }

  const token = process.env.MARKET_MIND_API_TOKEN?.trim();
  if (!token) return { error: "MARKET_MIND_API_TOKEN is not configured." };
  return {
    base: parsed.origin,
    headers: { Accept: "application/json", Authorization: `Bearer ${token}` },
  };
}

async function requestWorker(
  base: string,
  symbol: string,
  interval: string,
  headers: Record<string, string>,
  signal: AbortSignal,
  method: "GET" | "POST",
): Promise<WorkerHistory> {
  const query = new URLSearchParams({
    symbol,
    interval,
    limit: String(MAX_ROWS_PER_SYMBOL),
  });
  const response = await fetch(`${base}/api/terminal/research-bars?${query.toString()}`, {
    method,
    headers,
    cache: "no-store",
    signal,
  });
  const payload = await response.json().catch(() => null) as WorkerHistory | null;

  if (!response.ok) {
    const detail = typeof payload?.detail === "string"
      ? payload.detail
      : `Historical Worker returned HTTP ${response.status}`;
    throw new Error(`${symbol}: ${detail}`);
  }
  if (!payload || !Array.isArray(payload.bars)) {
    const detail = typeof payload?.detail === "string" ? payload.detail : "Historical Worker returned an invalid payload.";
    throw new Error(`${symbol}: ${detail}`);
  }
  if (payload.symbol !== symbol || payload.interval !== interval) {
    throw new Error(`${symbol}: historical Worker response identity did not match the request.`);
  }
  return payload;
}

async function loadBars(
  requestedSymbols: string[],
  interval: string,
  method: "GET" | "POST",
): Promise<ResearchBarsResult> {
  const config = workerConfig();
  if ("error" in config) return unavailable(config.error);
  if (!ALLOWED_INTERVALS.has(interval)) return unavailable("Unsupported historical interval.");

  const symbols = [...new Set(requestedSymbols)]
    .map((symbol) => symbol.trim().toUpperCase())
    .filter((symbol) => /^[A-Z0-9]{3,20}$/.test(symbol))
    .slice(0, 12);
  if (!symbols.length) return unavailable("No valid symbols were requested.");

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 25000);
  try {
    // Bound concurrent upstream load and preserve per-symbol errors without
    // turning a successful empty D1 result into a provider failure.
    const results = await Promise.all(symbols.map(async (symbol) => {
      try {
        return { symbol, payload: await requestWorker(config.base, symbol, interval, config.headers, controller.signal, method), error: null };
      } catch (error) {
        return { symbol, payload: null, error: error instanceof Error ? error.message : "Historical Worker request failed." };
      }
    }));

    const bars: ResearchBar[] = [];
    const errors: string[] = [];
    for (const result of results) {
      if (result.error) {
        errors.push(result.error);
        continue;
      }
      const payload = result.payload!;
      for (const candidate of payload.bars as WorkerBar[]) {
        if (!validBar(candidate)) continue;
        bars.push({
          symbol: result.symbol,
          interval,
          timestamp: candidate.timestamp,
          retrievedAt: candidate.retrieved_at,
          open: candidate.open,
          high: candidate.high,
          low: candidate.low,
          close: candidate.close,
          volume: candidate.volume,
          source: candidate.source,
          status: "historical",
        });
      }
      if (payload.warning && typeof payload.warning === "string") errors.push(`${result.symbol}: ${payload.warning}`);
    }

    if (!bars.length) {
      const allSucceeded = errors.length === 0;
      return {
        ...unavailable(allSucceeded
          ? "No historical OHLCV rows are stored in Cloudflare D1 for the requested symbols and interval."
          : errors.join("; ")),
        enabled: true,
      };
    }

    const sorted = bars.sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
    const newest = sorted.reduce((current, bar) =>
      Date.parse(bar.retrievedAt) > Date.parse(current.retrievedAt) ? bar : current
    );
    const freshnessMinutes = Math.max(0, Math.round((Date.now() - Date.parse(newest.retrievedAt)) / 60000));
    return {
      enabled: true,
      available: true,
      dataOrigin: "cloudflare-d1-historical-research",
      bars: sorted,
      asOf: newest.retrievedAt,
      freshnessMinutes,
      stale: freshnessMinutes > 60,
      detail: errors.length
        ? `Historical D1 observations loaded with warnings: ${errors.join("; ")}`
        : "Stored historical provider observations only; not live or execution-grade. Per-bar source and retrieval time are retained.",
    };
  } catch (error) {
    const detail = error instanceof Error && error.name === "AbortError"
      ? "Historical Worker request timed out."
      : error instanceof Error ? error.message : "Historical Worker is unavailable.";
    return unavailable(detail);
  } finally {
    clearTimeout(timer);
  }
}

/** Read stored D1 rows only. Safe for page-load and polling paths. */
export function readResearchBars(
  requestedSymbols: string[],
  interval = DEFAULT_INTERVAL,
): Promise<ResearchBarsResult> {
  return loadBars(requestedSymbols, interval, "GET");
}

/** Explicit ingestion operation. Never invoke from ordinary page-load polling. */
export function ingestResearchBars(
  requestedSymbols: string[],
  interval = DEFAULT_INTERVAL,
): Promise<ResearchBarsResult> {
  return loadBars(requestedSymbols, interval, "POST");
}
