/**
 * Cloudflare Worker for historical research OHLCV bars.
 *
 * Research-only boundary:
 * - GET reads stored historical bars from D1.
 * - POST explicitly ingests caller-supplied historical bars into D1.
 * - No live quotes, signals, forecasts, broker execution or order routing.
 * - Every bar keeps provider source, event time, retrieval time and status.
 */

import { ALLOWED_INTERVALS, MAX_ROWS_PER_SYMBOL, SYMBOL_PATTERN } from "./constants.ts";

export type ResearchBar = {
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

type D1Row = {
  symbol: string;
  interval: string;
  timestamp: string;
  retrieved_at: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source: string;
  status: string;
};

type D1Result<T> = {
  results: T[];
  success: boolean;
};

type D1RunResult = {
  success: boolean;
  changes: number;
};

type D1PreparedStatement = {
  bind(...values: unknown[]): D1PreparedStatement;
  all<T = D1Row>(): Promise<D1Result<T>>;
  run(): Promise<D1RunResult>;
};

type D1Database = {
  prepare(query: string): D1PreparedStatement;
  batch<T = D1RunResult>(statements: D1PreparedStatement[]): Promise<T[]>;
};

export type Env = {
  API_TOKEN: string;
  RESEARCH_DB: D1Database;
  /** Optional comma-separated canonical ingestion source IDs. */
  ALLOWED_INGESTION_SOURCES?: string;
};

const JSON_HEADERS = {
  "Content-Type": "application/json; charset=utf-8",
  "Cache-Control": "no-store",
} as const;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: JSON_HEADERS });
}

function unauthorized(): Response {
  return json({ detail: "Unauthorized", bars: [] }, 401);
}

function badRequest(detail: string): Response {
  return json({ detail, bars: [] }, 400);
}

function upstreamFailure(detail: string): Response {
  return json({ detail, bars: [] }, 502);
}

async function digest(value: string): Promise<Uint8Array> {
  const bytes = new TextEncoder().encode(value);
  return new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
}

/** Constant-time comparison over equal-length SHA-256 digests. */
function constantTimeEqual(left: Uint8Array, right: Uint8Array): boolean {
  if (left.length !== right.length) return false;
  let difference = 0;
  for (let index = 0; index < left.length; index += 1) {
    difference |= left[index] ^ right[index];
  }
  return difference === 0;
}

async function isAuthorized(request: Request, env: Env): Promise<boolean> {
  const expected = typeof env.API_TOKEN === "string" ? env.API_TOKEN.trim() : "";
  if (!expected) return false;

  const header = request.headers.get("authorization") ?? "";
  const match = /^Bearer[ \t]+(\S+)$/i.exec(header.trim());
  if (!match) return false;

  return constantTimeEqual(await digest(expected), await digest(match[1]));
}

type RequestParams = {
  symbol: string;
  interval: string;
  limit: number;
};

function parseParams(url: URL): RequestParams | string {
  const symbol = (url.searchParams.get("symbol") ?? "").trim().toUpperCase();
  const interval = url.searchParams.get("interval") ?? "4h";
  const rawLimit = url.searchParams.get("limit") ?? String(MAX_ROWS_PER_SYMBOL);
  const limit = Number(rawLimit);

  if (!SYMBOL_PATTERN.test(symbol)) return "symbol is invalid";
  if (!(ALLOWED_INTERVALS as readonly string[]).includes(interval)) {
    return "interval must be one of 15m,1h,4h,1d";
  }
  if (!Number.isInteger(limit) || limit < 1 || limit > MAX_ROWS_PER_SYMBOL) {
    return `limit must be between 1 and ${MAX_ROWS_PER_SYMBOL}`;
  }
  return { symbol, interval, limit };
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/** Normalize a timestamp to canonical UTC ISO form so keys sort and dedupe correctly. */
function canonicalTimestamp(value: unknown): string | null {
  if (typeof value !== "string" || !value.trim()) return null;
  const milliseconds = Date.parse(value);
  if (!Number.isFinite(milliseconds)) return null;
  return new Date(milliseconds).toISOString();
}

function allowedIngestionSources(env: Env): Set<string> {
  const raw = typeof env.ALLOWED_INGESTION_SOURCES === "string"
    ? env.ALLOWED_INGESTION_SOURCES
    : "";
  const values = raw.split(",").map((value) => value.trim()).filter(Boolean);
  return new Set(values);
}

/** Validate and normalize unknown JSON values before any persistence. */
function normalizeBar(
  value: unknown,
  allowedSources: ReadonlySet<string> | null = null,
): ResearchBar | null {
  if (typeof value !== "object" || value === null) return null;
  const bar = value as Record<string, unknown>;
  const timestamp = canonicalTimestamp(bar.timestamp);
  const retrievedAt = canonicalTimestamp(bar.retrieved_at);
  if (!timestamp || !retrievedAt) return null;
  if (Date.parse(retrievedAt) < Date.parse(timestamp)) return null;

  const values = [bar.open, bar.high, bar.low, bar.close, bar.volume];
  if (!values.every(isFiniteNumber)) return null;
  const [open, high, low, close, volume] = values;
  if (open <= 0 || high <= 0 || low <= 0 || close <= 0 || volume < 0) return null;
  if (high < Math.max(open, low, close)) return null;
  if (low > Math.min(open, high, close)) return null;
  if (typeof bar.source !== "string" || !bar.source.trim()) return null;
  const source = bar.source.trim();
  if (allowedSources && !allowedSources.has(source)) return null;
  if (bar.status !== "historical") return null;
  return {
    timestamp,
    retrieved_at: retrievedAt,
    open,
    high,
    low,
    close,
    volume,
    source,
    status: "historical",
  };
}

function toBar(row: D1Row): ResearchBar | null {
  return normalizeBar({
    timestamp: row.timestamp,
    retrieved_at: row.retrieved_at,
    open: row.open,
    high: row.high,
    low: row.low,
    close: row.close,
    volume: row.volume,
    source: row.source,
    status: row.status,
  });
}

async function readBars(
  env: Env,
  params: RequestParams,
): Promise<{ bars: ResearchBar[]; warning?: string }> {
  const result = await env.RESEARCH_DB.prepare(`
    SELECT symbol, interval, timestamp, retrieved_at, open, high, low, close, volume, source, status
    FROM research_ohlcv_bars
    WHERE symbol = ? AND interval = ? AND status = 'historical'
    ORDER BY timestamp DESC
    LIMIT ?
  `)
    .bind(params.symbol, params.interval, params.limit)
    .all<D1Row>();

  const rows = Array.isArray(result.results) ? result.results : [];
  const bars: ResearchBar[] = [];
  let rejected = 0;
  for (const row of rows) {
    const bar = toBar(row);
    if (bar) bars.push(bar);
    else rejected += 1;
  }
  bars.sort((left, right) => Date.parse(left.timestamp) - Date.parse(right.timestamp));
  return {
    bars,
    warning: rejected ? `${rejected} stored row(s) failed provenance validation and were withheld` : undefined,
  };
}

function buildPayload(
  params: RequestParams,
  bars: ResearchBar[],
  warning?: string,
): Record<string, unknown> {
  const sources = [...new Set(bars.map((bar) => bar.source))];
  const retrieved = bars
    .map((bar) => Date.parse(bar.retrieved_at))
    .filter(Number.isFinite);
  return {
    symbol: params.symbol,
    interval: params.interval,
    available: bars.length > 0,
    count: bars.length,
    bars,
    source: sources.length === 1 ? sources[0] : sources.length ? "mixed" : null,
    status: bars.length ? "historical" : "unavailable",
    retrieved_at: retrieved.length ? new Date(Math.max(...retrieved)).toISOString() : null,
    ...(warning ? { warning } : {}),
  };
}

async function handleGet(request: Request, env: Env): Promise<Response> {
  if (!(await isAuthorized(request, env))) return unauthorized();
  const parsed = parseParams(new URL(request.url));
  if (typeof parsed === "string") return badRequest(parsed);

  try {
    const { bars, warning } = await readBars(env, parsed);
    return json(buildPayload(parsed, bars, warning));
  } catch (error) {
    const detail = error instanceof Error ? error.message : "D1 read failed";
    return upstreamFailure(`Historical Worker storage unavailable: ${detail}`);
  }
}

async function handlePost(request: Request, env: Env): Promise<Response> {
  if (!(await isAuthorized(request, env))) return unauthorized();
  const parsed = parseParams(new URL(request.url));
  if (typeof parsed === "string") return badRequest(parsed);

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return badRequest("Ingestion payload must be valid JSON");
  }

  const rawBars = Array.isArray(body)
    ? body
    : body && typeof body === "object" && Array.isArray((body as { bars?: unknown }).bars)
      ? (body as { bars: unknown[] }).bars
      : null;
  if (!rawBars) return badRequest("Ingestion payload must contain a bars array");
  if (rawBars.length > MAX_ROWS_PER_SYMBOL) {
    return badRequest(`bars must contain at most ${MAX_ROWS_PER_SYMBOL} observations`);
  }

  const allowedSources = allowedIngestionSources(env);
  const bars: ResearchBar[] = [];
  for (const raw of rawBars) {
    const rawSource = raw && typeof raw === "object"
      ? (raw as Record<string, unknown>).source
      : undefined;
    if (
      typeof rawSource === "string"
      && rawSource.trim()
      && !allowedSources.has(rawSource.trim())
    ) {
      return badRequest("source is not in ALLOWED_INGESTION_SOURCES");
    }
    const bar = normalizeBar(raw, allowedSources);
    if (!bar) {
      return badRequest("All bars must carry valid timestamps, OHLCV, source and historical status");
    }
    bars.push(bar);
  }

  try {
    const statements = bars.map((bar) => env.RESEARCH_DB.prepare(`
      INSERT INTO research_ohlcv_bars (
        symbol, interval, timestamp, retrieved_at,
        open, high, low, close, volume, source, status
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'historical')
      ON CONFLICT(symbol, interval, timestamp, source) DO UPDATE SET
        retrieved_at = excluded.retrieved_at,
        open = excluded.open,
        high = excluded.high,
        low = excluded.low,
        close = excluded.close,
        volume = excluded.volume,
        source = excluded.source,
        status = 'historical'
    `).bind(
      parsed.symbol,
      parsed.interval,
      bar.timestamp,
      bar.retrieved_at,
      bar.open,
      bar.high,
      bar.low,
      bar.close,
      bar.volume,
      bar.source,
    ));
    // D1 batches are transactional: all writes commit or none do.
    await env.RESEARCH_DB.batch(statements);
  } catch (error) {
    const detail = error instanceof Error ? error.message : "D1 write failed";
    return upstreamFailure(`Historical Worker ingestion failed: ${detail}`);
  }

  try {
    const stored = await readBars(env, parsed);
    return json(buildPayload(parsed, stored.bars, stored.warning));
  } catch (error) {
    const detail = error instanceof Error ? error.message : "D1 read-back failed";
    return upstreamFailure(`Historical Worker read-back failed: ${detail}`);
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname !== "/api/terminal/research-bars") {
      return json({ detail: "Not found", bars: [] }, 404);
    }
    if (request.method === "GET") return handleGet(request, env);
    if (request.method === "POST") return handlePost(request, env);
    return json({ detail: "Method not allowed", bars: [] }, 405);
  },
};
