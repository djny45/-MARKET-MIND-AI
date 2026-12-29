/**
 * Direct public-provider quote bridge (server-side only).
 *
 * Used by /api/five-market when the configured research backend/Worker
 * provides no usable quotes. Prices come only from real public provider
 * responses over HTTPS with redirects blocked; every quote keeps its
 * provider, event time, retrieval time, currency and honest status:
 *
 * - Binance spot tickers  -> LIVE only while fresh, else UNAVAILABLE.
 * - Yahoo Finance chart   -> DELAYED while the session is active,
 *                            HISTORICAL for the last close. Never LIVE:
 *                            Yahoo is an unofficial, delayed snapshot source.
 *
 * No synthetic, seeded or simulated values are ever produced here: a
 * failed or malformed provider response becomes an UNAVAILABLE row
 * with a reason, never a guessed price.
 */

export type DirectQuote = {
  symbol: string;
  name: string;
  market_group: string;
  instrument_id: string;
  provider_symbol: string;
  currency: string;
  exchange: string | null;
  last: number | null;
  price: number | null;
  change_pct: number | null;
  status: "LIVE" | "DELAYED" | "HISTORICAL" | "UNAVAILABLE";
  source: string | null;
  timestamp: string | null;
  event_at: string | null;
  retrieved_at: string | null;
  stale: boolean;
  reason: string | null;
  price_unit: string | null;
  benchmark: string | null;
  freshness_seconds: number | null;
};

const BINANCE_HOST = "https://data-api.binance.vision";
const YAHOO_CHART_HOST = "https://query1.finance.yahoo.com";
const FETCH_TIMEOUT_MS = 8000;
const BINANCE_FRESH_MS = 120_000;
const YAHOO_DELAYED_MAX_AGE_MS = 48 * 60 * 60 * 1000;
const YAHOO_HISTORICAL_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

type CryptoSpec = { display: string; provider: string; name: string; group: string; expectedCurrency: string; priceUnit: string; benchmark: string };
type YahooSpec = { display: string; provider: string; name: string; group: string; expectedCurrency: string; priceUnit: string; benchmark: string };

const EXCLUDED_AMBIGUOUS_SYMBOLS = new Set(["WTI", "BRENT", "GOLD", "SILVER", "CRUDE", "CRUDEOIL"]);

export function isExcludedOrAmbiguousSymbol(symbol: string): boolean {
  const upper = symbol.trim().toUpperCase();
  if (!upper) return true;
  if (EXCLUDED_AMBIGUOUS_SYMBOLS.has(upper)) return true;
  if (upper.startsWith("MCX:") || upper.includes("MCX")) return true;
  return false;
}

export function isSourceAttested(source: string, attestedSources?: ReadonlySet<string>): boolean {
  if (attestedSources) {
    return attestedSources.has(source);
  }
  const raw = process.env.MARKET_MIND_ATTESTED_SOURCES ?? "";
  if (!raw.trim()) return false;
  const parsed = new Set(raw.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean));
  return parsed.has(source.toLowerCase());
}

export const CRYPTO_SPECS: CryptoSpec[] = [
  { display: "BTCUSD", provider: "BTCUSDT", name: "Bitcoin", group: "crypto", expectedCurrency: "USDT", priceUnit: "USDT per BTC (Binance Spot)", benchmark: "Binance Spot BTCUSDT" },
  { display: "ETHUSD", provider: "ETHUSDT", name: "Ethereum", group: "crypto", expectedCurrency: "USDT", priceUnit: "USDT per ETH (Binance Spot)", benchmark: "Binance Spot ETHUSDT" },
  { display: "SOLUSD", provider: "SOLUSDT", name: "Solana", group: "crypto", expectedCurrency: "USDT", priceUnit: "USDT per SOL (Binance Spot)", benchmark: "Binance Spot SOLUSDT" },
  { display: "BNBUSD", provider: "BNBUSDT", name: "BNB", group: "crypto", expectedCurrency: "USDT", priceUnit: "USDT per BNB (Binance Spot)", benchmark: "Binance Spot BNBUSDT" },
];

export const YAHOO_SPECS: YahooSpec[] = [
  // US equities / indices (display symbols match the backend catalogue).
  { display: "AAPL", provider: "AAPL", name: "Apple Inc.", group: "us", expectedCurrency: "USD", priceUnit: "USD per share", benchmark: "NASDAQ AAPL" },
  { display: "MSFT", provider: "MSFT", name: "Microsoft Corp.", group: "us", expectedCurrency: "USD", priceUnit: "USD per share", benchmark: "NASDAQ MSFT" },
  { display: "SPX", provider: "^GSPC", name: "S&P 500", group: "us", expectedCurrency: "USD", priceUnit: "USD index points", benchmark: "S&P 500 Index" },
  { display: "NDX", provider: "^NDX", name: "Nasdaq-100", group: "us", expectedCurrency: "USD", priceUnit: "USD index points", benchmark: "Nasdaq-100 Index" },
  // India (NSE via Yahoo suffix convention; identity from provider meta).
  { display: "NIFTY", provider: "^NSEI", name: "Nifty 50", group: "india", expectedCurrency: "INR", priceUnit: "INR index points (NSE)", benchmark: "NSE Nifty 50" },
  { display: "RELIANCE", provider: "RELIANCE.NS", name: "Reliance Industries", group: "india", expectedCurrency: "INR", priceUnit: "INR per share (NSE)", benchmark: "NSE RELIANCE" },
  { display: "TCS", provider: "TCS.NS", name: "Tata Consultancy Services", group: "india", expectedCurrency: "INR", priceUnit: "INR per share (NSE)", benchmark: "NSE TCS" },
  // FX spot pairs (Yahoo CCY feed; price currency is the quote currency).
  { display: "EURUSD", provider: "EURUSD=X", name: "Euro / US Dollar", group: "forex", expectedCurrency: "USD", priceUnit: "USD per EUR", benchmark: "FX Spot EUR/USD" },
  { display: "GBPUSD", provider: "GBPUSD=X", name: "British Pound / US Dollar", group: "forex", expectedCurrency: "USD", priceUnit: "USD per GBP", benchmark: "FX Spot GBP/USD" },
  { display: "USDJPY", provider: "USDJPY=X", name: "US Dollar / Japanese Yen", group: "forex", expectedCurrency: "JPY", priceUnit: "JPY per USD", benchmark: "FX Spot USD/JPY" },
  // USDINR=X is delisted on Yahoo (404 verified); no verified substitute — omitted rather than inverted/guessed.
  // Commodities: exact futures contracts as listed by the exchange.
  // COMEX gold/silver and NYMEX crude are USD futures; no conversion to
  // MCX or spot is applied or implied.
  { display: "XAUUSD", provider: "GC=F", name: "Gold COMEX futures", group: "commodities", expectedCurrency: "USD", priceUnit: "USD per troy ounce (COMEX futures, not spot/MCX)", benchmark: "COMEX GC=F futures" },
  { display: "XAGUSD", provider: "SI=F", name: "Silver COMEX futures", group: "commodities", expectedCurrency: "USD", priceUnit: "USD per troy ounce (COMEX futures, not spot/MCX)", benchmark: "COMEX SI=F futures" },
  { display: "XTIUSD", provider: "CL=F", name: "Crude oil NYMEX futures", group: "commodities", expectedCurrency: "USD", priceUnit: "USD per barrel (NYMEX futures, not spot/MCX)", benchmark: "NYMEX CL=F futures" },
];

function unavailableQuote(spec: CryptoSpec | YahooSpec, reason: string): DirectQuote {
  return {
    symbol: spec.display,
    name: spec.name,
    market_group: spec.group,
    instrument_id: `${spec.group}:${spec.display}`,
    provider_symbol: spec.provider,
    currency: spec.group === "crypto" ? "USDT" : "",
    exchange: null,
    last: null,
    price: null,
    change_pct: null,
    status: "UNAVAILABLE",
    source: null,
    timestamp: null,
    event_at: null,
    retrieved_at: null,
    stale: true,
    reason,
    price_unit: spec.priceUnit,
    benchmark: spec.benchmark,
    freshness_seconds: null,
  };
}

function finitePositive(value: unknown): number | null {
  const n = typeof value === "string" ? Number(value) : value;
  return typeof n === "number" && Number.isFinite(n) && n > 0 ? n : null;
}

export function parseBinanceTicker(
  raw: unknown,
  spec: CryptoSpec,
  now: Date,
  options?: { attestedSources?: ReadonlySet<string> },
): DirectQuote {
  if (isExcludedOrAmbiguousSymbol(spec.display)) {
    return { ...unavailableQuote(spec, "Ambiguous alias or unverified MCX contract conversion excluded"), retrieved_at: now.toISOString() };
  }
  const retrievedAt = now.toISOString();
  const row = raw as Record<string, unknown> | null;
  if (!row || row.symbol !== spec.provider) {
    return { ...unavailableQuote(spec, "Binance ticker identity mismatch"), retrieved_at: retrievedAt };
  }
  const last = finitePositive(row.lastPrice);
  const closeTime = typeof row.closeTime === "number" ? row.closeTime : Number(row.closeTime);
  if (last === null || !Number.isFinite(closeTime) || closeTime <= 0) {
    return { ...unavailableQuote(spec, "Binance ticker missing valid price or close time"), retrieved_at: retrievedAt };
  }
  const eventMs = closeTime;
  const ageMs = now.getTime() - eventMs;
  if (ageMs > BINANCE_FRESH_MS || ageMs < -60_000) {
    return {
      ...unavailableQuote(spec, "Binance ticker is stale or future-dated; refusing to present it as current"),
      retrieved_at: retrievedAt,
      timestamp: new Date(eventMs).toISOString(),
      event_at: new Date(eventMs).toISOString(),
    };
  }
  const attested = isSourceAttested("binance-public-spot", options?.attestedSources);
  const freshnessSeconds = Math.max(0, Math.round(ageMs / 1000));
  const changePct = Number(row.priceChangePercent);
  return {
    symbol: spec.display,
    name: spec.name,
    market_group: spec.group,
    instrument_id: `${spec.group}:${spec.display}`,
    provider_symbol: spec.provider,
    currency: spec.expectedCurrency,
    exchange: "Binance Spot",
    last,
    price: last,
    change_pct: Number.isFinite(changePct) ? changePct : null,
    status: attested ? "LIVE" : "DELAYED",
    source: "binance-public-spot",
    timestamp: new Date(eventMs).toISOString(),
    event_at: new Date(eventMs).toISOString(),
    retrieved_at: retrievedAt,
    stale: false,
    reason: attested ? null : "Unattested public spot feed; operator attestation required for LIVE label",
    price_unit: spec.priceUnit,
    benchmark: spec.benchmark,
    freshness_seconds: freshnessSeconds,
  };
}

function parseYahooFields(
  meta: Record<string, unknown>,
  spec: YahooSpec,
  now: Date,
  source: string,
): DirectQuote {
  const retrievedAt = now.toISOString();
  const price = finitePositive(meta.regularMarketPrice);
  const eventSec = typeof meta.regularMarketTime === "number" ? meta.regularMarketTime : Number(meta.regularMarketTime);
  const currency = typeof meta.currency === "string" && meta.currency.trim() ? meta.currency : null;
  if (isExcludedOrAmbiguousSymbol(spec.display)) {
    return { ...unavailableQuote(spec, "Ambiguous alias or unverified MCX contract conversion excluded"), retrieved_at: retrievedAt };
  }
  if (price === null || !Number.isFinite(eventSec) || eventSec <= 0 || !currency) {
    return { ...unavailableQuote(spec, "Yahoo chart missing valid price, time or currency"), retrieved_at: retrievedAt };
  }
  if (spec.expectedCurrency && currency.toUpperCase() !== spec.expectedCurrency.toUpperCase()) {
    return {
      ...unavailableQuote(spec, `Currency/unit mismatch: expected ${spec.expectedCurrency}, got ${currency}`),
      currency,
      retrieved_at: retrievedAt,
    };
  }
  const eventMs = eventSec * 1000;
  const ageMs = now.getTime() - eventMs;
  const marketState = typeof meta.marketState === "string" ? meta.marketState : "";
  const exchange = typeof meta.fullExchangeName === "string" && meta.fullExchangeName.trim()
    ? meta.fullExchangeName
    : typeof meta.exchangeName === "string" ? meta.exchangeName : null;
  const activeStates = new Set(["REGULAR", "PRE", "PREPRE", "POST", "POSTPOST"]);
  let status: DirectQuote["status"];
  const staleOrFuture = ageMs < -300_000;
  if (activeStates.has(marketState)) {
    if (ageMs > YAHOO_DELAYED_MAX_AGE_MS || staleOrFuture) {
      return {
        ...unavailableQuote(spec, "Yahoo quote timestamp is stale or future-dated"),
        currency, exchange, retrieved_at: retrievedAt,
        timestamp: new Date(eventMs).toISOString(), event_at: new Date(eventMs).toISOString(),
      };
    }
    status = "DELAYED";
  } else if (marketState === "CLOSED") {
    if (ageMs > YAHOO_HISTORICAL_MAX_AGE_MS || staleOrFuture) {
      return {
        ...unavailableQuote(spec, "Yahoo last-close timestamp is too old to present"),
        currency, exchange, retrieved_at: retrievedAt,
        timestamp: new Date(eventMs).toISOString(), event_at: new Date(eventMs).toISOString(),
      };
    }
    status = "HISTORICAL";
  } else if (!marketState) {
    // Yahoo chart meta omits marketState for many symbols. Label purely by
    // freshness of regularMarketTime: near-current snapshots are DELAYED
    // (never LIVE), older ones are the last close (HISTORICAL).
    if (staleOrFuture || ageMs > YAHOO_HISTORICAL_MAX_AGE_MS) {
      return {
        ...unavailableQuote(spec, "Yahoo quote timestamp is stale, future-dated or too old to present"),
        currency, exchange, retrieved_at: retrievedAt,
        timestamp: new Date(eventMs).toISOString(), event_at: new Date(eventMs).toISOString(),
      };
    }
    status = ageMs <= 20 * 60_000 ? "DELAYED" : "HISTORICAL";
  } else {
    return {
      ...unavailableQuote(spec, `Yahoo market state ${marketState} is not quotable`),
      currency, exchange, retrieved_at: retrievedAt,
    };
  }
  const changePct = Number(meta.regularMarketChangePercent);
  return {
    symbol: spec.display,
    name: spec.name,
    market_group: spec.group,
    instrument_id: `${spec.group}:${spec.display}`,
    provider_symbol: spec.provider,
    currency,
    exchange,
    last: price,
    price,
    change_pct: Number.isFinite(changePct) ? changePct : null,
    status,
    source,
    timestamp: new Date(eventMs).toISOString(),
    event_at: new Date(eventMs).toISOString(),
    retrieved_at: retrievedAt,
    stale: false,
    reason: null,
    price_unit: spec.priceUnit,
    benchmark: spec.benchmark,
    freshness_seconds: Math.max(0, Math.round(ageMs / 1000)),
  };
}

export function parseYahooMeta(raw: unknown, spec: YahooSpec, now: Date): DirectQuote {
  const meta = ((raw as any)?.chart?.result?.[0]?.meta ?? null) as Record<string, unknown> | null;
  if (!meta || meta.symbol !== spec.provider) {
    return { ...unavailableQuote(spec, "Yahoo chart identity mismatch"), retrieved_at: now.toISOString() };
  }
  return parseYahooFields(meta, spec, now, "yahoo-finance-chart");
}

export function parseYahooQuote(row: unknown, spec: YahooSpec, now: Date): DirectQuote {
  const quoteRow = row as Record<string, unknown> | null;
  if (!quoteRow || quoteRow.symbol !== spec.provider) {
    return { ...unavailableQuote(spec, "Yahoo quote identity mismatch"), retrieved_at: now.toISOString() };
  }
  return parseYahooFields(quoteRow, spec, now, "yahoo-finance-quote");
}

// --- Yahoo v7 quote session (cookie + crumb bootstrap, REA-verified) ---
let yahooSessionCache: { cookie: string; crumb: string } | null = null;

function collectCookies(response: Response, prior = ""): string {
  const pairs: string[] = prior ? prior.split("; ").filter(Boolean) : [];
  const seen = new Set(pairs.map((pair) => pair.split("=")[0]));
  for (const raw of (response.headers as any).getSetCookie?.() ?? []) {
    const pair = raw.split(";")[0];
    const name = pair.split("=")[0];
    if (name && !seen.has(name)) { pairs.push(pair); seen.add(name); }
  }
  return pairs.join("; ");
}

async function bootstrapYahooSession(signal: AbortSignal): Promise<{ cookie: string; crumb: string }> {
  const headers: Record<string, string> = {
    Accept: "*/*",
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
  };
  const boot = await fetch("https://fc.yahoo.com/", { headers, cache: "no-store", redirect: "follow", signal });
  let cookie = collectCookies(boot);
  const crumbResp = await fetch(`${YAHOO_CHART_HOST.replace("query1", "query2")}/v1/test/getcrumb`, {
    headers: { ...headers, ...(cookie ? { Cookie: cookie } : {}) },
    cache: "no-store",
    redirect: "error",
    signal,
  });
  cookie = collectCookies(crumbResp, cookie);
  if (!crumbResp.ok) throw new Error(`Yahoo crumb HTTP ${crumbResp.status}`);
  const crumb = (await crumbResp.text()).trim();
  if (!crumb || crumb.toLowerCase().startsWith("too many") || crumb.startsWith("<")) {
    throw new Error("Yahoo crumb unavailable");
  }
  yahooSessionCache = { cookie, crumb };
  return yahooSessionCache;
}

const YAHOO_QUOTE_FIELDS = [
  "symbol", "shortName", "longName", "regularMarketPrice", "regularMarketChange",
  "regularMarketChangePercent", "regularMarketTime", "currency", "fullExchangeName",
  "exchange", "marketState", "quoteType", "regularMarketPreviousClose",
].join(",");

async function fetchYahooV7Quotes(specs: YahooSpec[], signal: AbortSignal): Promise<Map<string, unknown>> {
  const session = yahooSessionCache ?? (await bootstrapYahooSession(signal));
  const symbols = specs.map((s) => s.provider).join(",");
  const url = `${YAHOO_CHART_HOST.replace("query1", "query2")}/v7/finance/quote?symbols=${encodeURIComponent(symbols)}&fields=${encodeURIComponent(YAHOO_QUOTE_FIELDS)}&lang=en-US&region=US&crumb=${encodeURIComponent(session.crumb)}`;
  const doFetch = (active: { cookie: string; crumb: string }, activeUrl: string) => fetch(activeUrl, {
    headers: {
      Accept: "application/json",
      "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
      ...(active.cookie ? { Cookie: active.cookie } : {}),
    },
    cache: "no-store",
    redirect: "error",
    signal,
  });
  let response = await doFetch(session, url);
  if (response.status === 401 || response.status === 403) {
    yahooSessionCache = null;
    const refreshed = await bootstrapYahooSession(signal);
    const retryUrl = url.replace(/crumb=[^&]+/, `crumb=${encodeURIComponent(refreshed.crumb)}`);
    response = await doFetch(refreshed, retryUrl);
  }
  if (!response.ok) throw new Error(`Yahoo v7 quote HTTP ${response.status}`);
  const payload: any = await response.json();
  const rows = payload?.quoteResponse?.result;
  if (!Array.isArray(rows)) throw new Error("Yahoo v7 quote malformed payload");
  return new Map(rows.filter((r: any) => r && typeof r.symbol === "string").map((r: any) => [r.symbol, r]));
}

async function fetchJsonNoRedirect(url: string, signal: AbortSignal): Promise<unknown> {
  const response = await fetch(url, {
    headers: { Accept: "application/json", "User-Agent": "MARKET-MIND-AI terminal research bridge/1.0" },
    cache: "no-store",
    redirect: "error",
    signal,
  });
  if (!response.ok) throw new Error(`provider HTTP ${response.status}`);
  return response.json();
}

export type DirectBar = {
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

/**
 * Parse Binance public klines ([openTime, open, high, low, close, volume, ...])
 * into chart bars. Rows failing OHLC coherence or finiteness are dropped;
 * malformed payloads yield no bars (never fabricated candles).
 */
export function parseBinanceKlines(
  raw: unknown,
  spec: CryptoSpec,
  interval: string,
  now: Date = new Date(),
): DirectBar[] {
  if (!Array.isArray(raw)) return [];
  const retrievedAt = now.toISOString();
  const bars: DirectBar[] = [];
  for (const row of raw) {
    if (!Array.isArray(row) || row.length < 6) continue;
    const openTime = Number(row[0]);
    const open = finitePositive(row[1]);
    const high = finitePositive(row[2]);
    const low = finitePositive(row[3]);
    const close = finitePositive(row[4]);
    const volumeRaw = Number(row[5]);
    if (!Number.isFinite(openTime) || openTime <= 0 || open === null || high === null || low === null || close === null) continue;
    if (!Number.isFinite(volumeRaw) || volumeRaw < 0) continue;
    if (high < Math.max(open, low, close) || low > Math.min(open, high, close)) continue;
    bars.push({
      symbol: spec.display,
      interval,
      timestamp: new Date(openTime).toISOString(),
      retrievedAt,
      open,
      high,
      low,
      close,
      volume: volumeRaw,
      source: "binance-public-direct",
      status: "historical",
    });
  }
  return bars;
}

/** Keyless Binance klines for one display symbol (crypto specs only). */
export async function fetchDirectKlines(
  displaySymbol: string,
  interval: string,
  limit = 120,
): Promise<DirectBar[]> {
  const spec = CRYPTO_SPECS.find((s) => s.display === displaySymbol);
  if (!spec) return [];
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const payload = await fetchJsonNoRedirect(
      `${BINANCE_HOST}/api/v3/klines?symbol=${spec.provider}&interval=${encodeURIComponent(interval)}&limit=${limit}`,
      controller.signal,
    );
    return parseBinanceKlines(payload, spec, interval);
  } catch {
    return [];
  } finally {
    clearTimeout(timer);
  }
}

export async function fetchDirectFiveMarket(now: Date = new Date()): Promise<{
  generated_at: string;
  markets: Array<{ market_group: string; market_status: string; headline: string; quotes: DirectQuote[] }>;
}> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  const groups = new Map<string, DirectQuote[]>();
  const put = (group: string, quote: DirectQuote) => {
    const list = groups.get(group) ?? [];
    list.push(quote);
    groups.set(group, list);
  };
  try {
    // Crypto via Binance public spot tickers (single batched request).
    try {
      const symbols = encodeURIComponent(JSON.stringify(CRYPTO_SPECS.map((s) => s.provider)));
      const payload = await fetchJsonNoRedirect(
        `${BINANCE_HOST}/api/v3/ticker/24hr?symbols=${symbols}`,
        controller.signal,
      );
      const rows = Array.isArray(payload) ? payload : [];
      const receivedAt = new Date();
      for (const spec of CRYPTO_SPECS) {
        const row = rows.find((r: any) => r && r.symbol === spec.provider);
        put(spec.group, row ? parseBinanceTicker(row, spec, receivedAt) : unavailableQuote(spec, "Binance ticker missing from provider response"));
      }
    } catch {
      for (const spec of CRYPTO_SPECS) put(spec.group, unavailableQuote(spec, "Binance public ticker request failed"));
    }
    // Equities/indices/FX/commodities via Yahoo v7 quote (marketState
    // included; cookie+crumb bootstrapped server-side, no credentials).
    // Any failure falls back to per-symbol chart meta below.
    let v7Rows: Map<string, unknown> | null = null;
    try {
      v7Rows = await fetchYahooV7Quotes(YAHOO_SPECS, controller.signal);
    } catch {
      v7Rows = null;
    }
    if (v7Rows) {
      const receivedAt = new Date();
      for (const spec of YAHOO_SPECS) {
        const row = v7Rows.get(spec.provider);
        put(spec.group, row ? parseYahooQuote(row, spec, receivedAt) : unavailableQuote(spec, "Yahoo quote missing from provider response"));
      }
    } else {
      await Promise.all(YAHOO_SPECS.map(async (spec) => {
        try {
          const encoded = encodeURIComponent(spec.provider);
          const payload = await fetchJsonNoRedirect(
            `${YAHOO_CHART_HOST}/v8/finance/chart/${encoded}?interval=1d&range=5d&events=history`,
            controller.signal,
          );
          put(spec.group, parseYahooMeta(payload, spec, new Date()));
        } catch {
          put(spec.group, unavailableQuote(spec, "Yahoo chart request failed"));
        }
      }));
    }
  } finally {
    clearTimeout(timer);
  }
  const order = ["us", "india", "forex", "crypto", "commodities"];
  const markets = order.map((group) => {
    const quotes = groups.get(group) ?? [];
    const usable = quotes.filter((q) => q.status !== "UNAVAILABLE").length;
    return {
      market_group: group,
      market_status: usable > 0 ? "open" : "unavailable",
      headline: usable > 0 ? "DIRECT PUBLIC PROVIDER QUOTES" : "NO PROVIDER OBSERVATION",
      quotes,
    };
  });
  return { generated_at: now.toISOString(), markets };
}
