/**
 * Hardened read-only proxy for a fixed set of public research endpoints.
 * No arbitrary URL is accepted; no browser-supplied credential is forwarded.
 */
export const dynamic = "force-dynamic";

const TIMEOUT_MS = 8_000;
const RATE_WINDOW_MS = 60_000;
const RATE_MAX = 30;
const visits = new Map<string, { count: number; resetAt: number }>();

type Endpoint = {
  build: (params: URLSearchParams) => string | null;
  accept: string;
  headers?: Record<string, string>;
};

function symbolParam(params: URLSearchParams, key = "symbol"): string | null {
  const value = params.get(key)?.trim().toUpperCase() ?? "";
  return /^[A-Z0-9._^=-]{1,24}$/.test(value) ? value : null;
}

function intervalParam(params: URLSearchParams): string | null {
  const value = params.get("interval")?.trim() ?? "";
  return ["1m", "15m", "1h", "4h", "1d"].includes(value) ? value : null;
}

const ENDPOINTS: Record<string, Endpoint> = {
  binance_depth: {
    accept: "application/json",
    build: (params) => {
      const symbol = symbolParam(params);
      return symbol ? `https://data-api.binance.vision/api/v3/depth?symbol=${encodeURIComponent(symbol)}&limit=20` : null;
    },
  },
  binance_klines: {
    accept: "application/json",
    build: (params) => {
      const symbol = symbolParam(params);
      const interval = intervalParam(params);
      return symbol && interval
        ? `https://data-api.binance.vision/api/v3/klines?symbol=${encodeURIComponent(symbol)}&interval=${interval}&limit=60`
        : null;
    },
  },
  binance_ticker: {
    accept: "application/json",
    build: (params) => {
      const symbol = symbolParam(params);
      return symbol ? `https://data-api.binance.vision/api/v3/ticker/24hr?symbol=${encodeURIComponent(symbol)}` : null;
    },
  },
  yahoo_quote: {
    accept: "application/json",
    build: (params) => {
      const symbol = symbolParam(params);
      return symbol ? `https://query1.finance.yahoo.com/v7/finance/quote?symbols=${encodeURIComponent(symbol)}` : null;
    },
    // Optional server-side-only credential; never accepted from the browser.
    headers: process.env.YAHOO_API_TOKEN ? { Authorization: `Bearer ${process.env.YAHOO_API_TOKEN}` } : undefined,
  },
  frankfurter_fx: {
    accept: "application/json",
    build: () => "https://api.frankfurter.app/latest?from=USD&to=INR,EUR",
  },
  fred_wti: {
    accept: "text/csv",
    build: () => "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DCOILWTICO",
  },
};

function rateLimited(key: string): boolean {
  const now = Date.now();
  const entry = visits.get(key);
  if (!entry || now > entry.resetAt) {
    visits.set(key, { count: 1, resetAt: now + RATE_WINDOW_MS });
    return false;
  }
  entry.count += 1;
  return entry.count > RATE_MAX;
}

export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const name = params.get("endpoint") ?? "";
  const endpoint = ENDPOINTS[name];
  if (!endpoint) {
    return Response.json({ error: "Unsupported endpoint", allowed: Object.keys(ENDPOINTS) }, { status: 400 });
  }
  const target = endpoint.build(params);
  if (!target) {
    return Response.json({ error: "Invalid or missing parameter" }, { status: 400 });
  }
  const ip = request.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "unknown";
  if (rateLimited(`${ip}:${name}`)) {
    return Response.json({ error: "Rate limit exceeded" }, { status: 429 });
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const upstream = await fetch(target, {
      method: "GET",
      redirect: "error",
      cache: "no-store",
      signal: controller.signal,
      headers: {
        Accept: endpoint.accept,
        "User-Agent": "MARKET-MIND-AI research proxy/1.0",
        ...(endpoint.headers ?? {}),
      },
    });
    const body = await upstream.text();
    return new Response(body, {
      status: upstream.status,
      headers: {
        "Content-Type": upstream.headers.get("content-type") ?? "application/octet-stream",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch (error) {
    return Response.json(
      { error: "Upstream unavailable", detail: error instanceof Error && error.name === "AbortError" ? "timeout" : "fetch failed" },
      { status: 502 },
    );
  } finally {
    clearTimeout(timer);
  }
}
