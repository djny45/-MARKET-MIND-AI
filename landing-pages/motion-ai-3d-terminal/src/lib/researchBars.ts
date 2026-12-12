/**
 * Server-side bridge to the Cloudflare D1 historical OHLCV API.
 * Reads are always GET; ingestion is an explicit POST operation.
 * This feed is historical research data, never LIVE or execution-grade.
 *
 * The FastAPI backend token is deliberately not used here: the Cloudflare
 * Worker has its own bearer credential. Both remain server-only.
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
  /** True only when a Worker request failed; an empty successful read is false. */
  upstreamFailure: boolean;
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

type ValidWorkerBar = {
  timestamp: string;
  retrieved_at: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source: string;
  status: "historical";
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

export const DEFAULT_INTERVAL = "4h";
export const ALLOWED_INTERVALS = new Set(["15m", "1h", "4h", "1d"]);
export const SYMBOL_PATTERN = /^[A-Z0-9]{2,10}(?:\/[A-Z0-9]{2,10})?$/;
export const MAX_ROWS_PER_SYMBOL = 500;
const MAX_SYMBOLS = 12;
const APPROVED_WORKER_HOST = "market-mind-research-api.market-mind-research.workers.dev";
const DEFAULT_SYMBOLS = ["BTCUSD", "ETHUSD", "SOLUSD", "BNBUSD"];
const REQUEST_TIMEOUT_MS = 25_000;

function unavailable(detail: string, upstreamFailure = false): ResearchBarsResult {
  return {
    enabled: false,
    available: false,
    dataOrigin: "cloudflare-d1-historical-research",
    bars: [],
    asOf: null,
    freshnessMinutes: null,
    stale: false,
    detail,
    upstreamFailure,
  };
}

/** One symbol policy for both URL parsing and Worker request normalization. */
export function normalizeSymbols(requestedSymbols: string[]): string[] {
  const normalized = requestedSymbols
    .map((symbol) => symbol.trim().toUpperCase())
    .filter((symbol) => SYMBOL_PATTERN.test(symbol));
  return [...new Set(normalized)].slice(0, MAX_SYMBOLS);
}

export function parseSymbols(value: string | null): string[] {
  return normalizeSymbols((value ?? DEFAULT_SYMBOLS.join(",")).split(","));
}

function validBar(value: unknown): value is ValidWorkerBar {
  if (typeof value !== "object" || value === null) return false;
  const bar = value as WorkerBar;
  if (typeof bar.timestamp !== "string" || typeof bar.retrieved_at !== "string") return false;
  const eventMs = Date.parse(bar.timestamp);
  const retrievalMs = Date.parse(bar.retrieved_at);
  if (!Number.isFinite(eventMs) || !Number.isFinite(retrievalMs) || retrievalMs < eventMs) return false;

  const values = [bar.open, bar.high, bar.low, bar.close, bar.volume];
  if (!values.every((item): item is number => typeof item === "number" && Number.isFinite(item))) return false;
  const [open, high, low, close, volume] = values;
  if (low <= 0 || volume < 0) return false;
  if (high < Math.max(open, low, close)) return false;
  if (low > Math.min(open, high, close)) return false;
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

  const token = process.env.MARKET_MIND_HISTORY_API_TOKEN?.trim();
  if (!token) return { error: "MARKET_MIND_HISTORY_API_TOKEN is not configured." };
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
  bars?: unknown[],
): Promise<WorkerHistory> {
  const query = new URLSearchParams({
    symbol,
    interval,
    limit: String(MAX_ROWS_PER_SYMBOL),
  });
  const requestHeaders: Record<string, string> = { ...headers };
  const init: RequestInit = {
    method,
    headers: requestHeaders,
    cache: "no-store",
    signal,
  };
  if (method === "POST") {
    requestHeaders["Content-Type"] = "application/json";
    init.body = JSON.stringify({ bars: bars ?? [] });
  }
  const response = await fetch(`${base}/api/terminal/research-bars?${query.toString()}`, init);
  const raw = await response.text();
  let parsed: unknown = null;
  if (raw) {
    try { parsed = JSON.parse(raw); } catch { parsed = null; }
  }

  if (!response.ok) {
    const payload = parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? parsed as WorkerHistory
      : null;
    const detail = payload && typeof payload.detail === "string"
      ? payload.detail
      : `Historical Worker returned HTTP ${response.status}`;
    throw new Error(`${symbol}: ${detail}`);
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error(`${symbol}: Historical Worker returned an invalid payload.`);
  }
  const payload = parsed as WorkerHistory;
  if (!Array.isArray(payload.bars)) {
    const detail = typeof payload.detail === "string" ? payload.detail : "Historical Worker returned an invalid payload.";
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
  bars?: unknown[],
): Promise<ResearchBarsResult> {
  const config = workerConfig();
  if ("error" in config) return unavailable(config.error);
  if (!ALLOWED_INTERVALS.has(interval)) return unavailable("Unsupported historical interval.");

  const symbols = normalizeSymbols(requestedSymbols);
  if (!symbols.length) return unavailable("No valid symbols were requested.");

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    // Bound concurrent upstream load and preserve per-symbol errors without
    // turning a successful empty D1 result into a provider failure.
    const results = await Promise.all(symbols.map(async (symbol) => {
      try {
        const payload = await requestWorker(config.base, symbol, interval, config.headers, controller.signal, method, bars);
        return { symbol, payload, error: null };
      } catch (error) {
        const detail = error instanceof Error && error.name === "AbortError"
          ? `${symbol}: Historical Worker request timed out.`
          : error instanceof Error ? error.message : `${symbol}: Historical Worker request failed.`;
        return { symbol, payload: null, error: detail };
      }
    }));

    const collected: ResearchBar[] = [];
    const errors: string[] = [];
    const warnings: string[] = [];
    for (const result of results) {
      if (result.error) {
        errors.push(result.error);
        continue;
      }
      const payload = result.payload!;
      // Enforce the per-symbol row bound before validation or accumulation.
      const bounded = (payload.bars as unknown[]).slice(0, MAX_ROWS_PER_SYMBOL);
      for (const candidate of bounded) {
        if (!validBar(candidate)) continue;
        collected.push({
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
      if (typeof payload.warning === "string" && payload.warning.trim()) {
        warnings.push(`${result.symbol}: ${payload.warning}`);
      }
    }

    if (!collected.length) {
      const detail = errors[0] ?? warnings[0]
        ?? "No historical OHLCV rows are stored in Cloudflare D1 for the requested symbols and interval.";
      return {
        ...unavailable(detail, errors.length > 0),
        enabled: true,
      };
    }

    const sorted = collected.sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
    const newest = sorted.reduce((current, bar) =>
      Date.parse(bar.retrievedAt) > Date.parse(current.retrievedAt) ? bar : current
    );
    const freshnessMinutes = Math.max(0, Math.round((Date.now() - Date.parse(newest.retrievedAt)) / 60000));
    const notices = [...errors, ...warnings];
    return {
      enabled: true,
      available: true,
      dataOrigin: "cloudflare-d1-historical-research",
      bars: sorted,
      asOf: newest.retrievedAt,
      freshnessMinutes,
      stale: freshnessMinutes > 60,
      detail: notices.length
        ? `Historical D1 observations loaded with warnings: ${notices.join("; ")}`
        : "Stored historical provider observations only; not live or execution-grade. Per-bar source and retrieval time are retained.",
      upstreamFailure: errors.length > 0,
    };
  } catch (error) {
    const detail = error instanceof Error ? error.message : "Historical Worker is unavailable.";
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
  bars?: unknown[],
): Promise<ResearchBarsResult> {
  if (!Array.isArray(bars)) {
    return Promise.resolve(unavailable("Ingestion requires a bars array.", false));
  }
  if (bars.length > MAX_ROWS_PER_SYMBOL) {
    return Promise.resolve(
      unavailable(`Ingestion accepts at most ${MAX_ROWS_PER_SYMBOL} bars.`, false),
    );
  }
  const symbols = normalizeSymbols(requestedSymbols);
  if (symbols.length !== 1) {
    return Promise.resolve(
      unavailable(
        "Ingestion requires exactly one symbol per request; refusing to duplicate bars across symbols.",
        false,
      ),
    );
  }
  return loadBars(symbols, interval, "POST", bars);
}
