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
};

const BINANCE_HOST = "https://data-api.binance.vision";
const YAHOO_CHART_HOST = "https://query1.finance.yahoo.com";
const FETCH_TIMEOUT_MS = 8000;
const BINANCE_FRESH_MS = 120_000;
const YAHOO_DELAYED_MAX_AGE_MS = 48 * 60 * 60 * 1000;
const YAHOO_HISTORICAL_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

type CryptoSpec = { display: string; provider: string; name: string; group: string };
type YahooSpec = { display: string; provider: string; name: string; group: string };

export const CRYPTO_SPECS: CryptoSpec[] = [
  { display: "BTCUSD", provider: "BTCUSDT", name: "Bitcoin", group: "crypto" },
  { display: "ETHUSD", provider: "ETHUSDT", name: "Ethereum", group: "crypto" },
  { display: "SOLUSD", provider: "SOLUSDT", name: "Solana", group: "crypto" },
  { display: "BNBUSD", provider: "BNBUSDT", name: "BNB", group: "crypto" },
];

export const YAHOO_SPECS: YahooSpec[] = [
  // US equities / indices (display symbols match the backend catalogue).
  { display: "AAPL", provider: "AAPL", name: "Apple Inc.", group: "us" },
  { display: "MSFT", provider: "MSFT", name: "Microsoft Corp.", group: "us" },
  { display: "SPX", provider: "^GSPC", name: "S&P 500", group: "us" },
  { display: "NDX", provider: "^NDX", name: "Nasdaq-100", group: "us" },
  // India (NSE via Yahoo suffix convention; identity from provider meta).
  { display: "NIFTY", provider: "^NSEI", name: "Nifty 50", group: "india" },
  { display: "RELIANCE", provider: "RELIANCE.NS", name: "Reliance Industries", group: "india" },
  { display: "TCS", provider: "TCS.NS", name: "Tata Consultancy Services", group: "india" },
  // FX spot pairs (Yahoo CCY feed; price currency is the quote currency).
  { display: "EURUSD", provider: "EURUSD=X", name: "Euro / US Dollar", group: "forex" },
  { display: "GBPUSD", provider: "GBPUSD=X", name: "British Pound / US Dollar", group: "forex" },
  { display: "USDJPY", provider: "USDJPY=X", name: "US Dollar / Japanese Yen", group: "forex" },
  // USDINR=X is delisted on Yahoo (404 verified); no verified substitute — omitted rather than inverted/guessed.
  // Commodities: exact futures contracts as listed by the exchange.
  // COMEX gold/silver and NYMEX crude are USD futures; no conversion to
  // MCX or spot is applied or implied.
  { display: "XAUUSD", provider: "GC=F", name: "Gold COMEX futures", group: "commodities" },
  { display: "XAGUSD", provider: "SI=F", name: "Silver COMEX futures", group: "commodities" },
  { display: "XTIUSD", provider: "CL=F", name: "Crude oil NYMEX futures", group: "commodities" },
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
  };
}

function finitePositive(value: unknown): number | null {
  const n = typeof value === "string" ? Number(value) : value;
  return typeof n === "number" && Number.isFinite(n) && n > 0 ? n : null;
}

export function parseBinanceTicker(raw: unknown, spec: CryptoSpec, now: Date): DirectQuote {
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
  const changePct = Number(row.priceChangePercent);
  return {
    symbol: spec.display,
    name: spec.name,
    market_group: spec.group,
    instrument_id: `${spec.group}:${spec.display}`,
    provider_symbol: spec.provider,
    currency: "USDT",
    exchange: "Binance Spot",
    last,
    price: last,
    change_pct: Number.isFinite(changePct) ? changePct : null,
    status: "LIVE",
    source: "binance-public-spot",
    timestamp: new Date(eventMs).toISOString(),
    event_at: new Date(eventMs).toISOString(),
    retrieved_at: retrievedAt,
    stale: false,
    reason: null,
  };
}

export function parseYahooMeta(raw: unknown, spec: YahooSpec, now: Date): DirectQuote {
  const retrievedAt = now.toISOString();
  const meta = ((raw as any)?.chart?.result?.[0]?.meta ?? null) as Record<string, unknown> | null;
  if (!meta || meta.symbol !== spec.provider) {
    return { ...unavailableQuote(spec, "Yahoo chart identity mismatch"), retrieved_at: retrievedAt };
  }
  const price = finitePositive(meta.regularMarketPrice);
  const eventSec = typeof meta.regularMarketTime === "number" ? meta.regularMarketTime : Number(meta.regularMarketTime);
  const currency = typeof meta.currency === "string" && meta.currency.trim() ? meta.currency : null;
  if (price === null || !Number.isFinite(eventSec) || eventSec <= 0 || !currency) {
    return { ...unavailableQuote(spec, "Yahoo chart missing valid price, time or currency"), retrieved_at: retrievedAt };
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
    source: "yahoo-finance-chart",
    timestamp: new Date(eventMs).toISOString(),
    event_at: new Date(eventMs).toISOString(),
    retrieved_at: retrievedAt,
    stale: false,
    reason: null,
  };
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
    // Equities/indices/FX/commodities via Yahoo chart meta (parallel, bounded by the shared timeout).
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
