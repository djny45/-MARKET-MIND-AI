/**
 * Shared frontend market-quote state contract.
 *
 * One canonical normalization of the /api/five-market payload, consumed by
 * the Five-Market board, the global header connection status, the ticker
 * tape, MarketStrip and the Global Watchlist — so every panel shows the
 * same validated observations. Agent telemetry/snapshot state is kept
 * strictly separate: a snapshot outage never blacks out valid quotes,
 * and valid quotes never invent agent/consensus state.
 */
import type { InstrumentView } from "./types";
import type { MarketKey } from "./market";

export type FiveMarketQuote = {
  symbol: string;
  name: string;
  market_group: string;
  currency: string;
  last: number | null;
  price: number | null;
  change_pct: number | null;
  timestamp: string | null;
  event_at?: string | null;
  retrieved_at: string | null;
  status: string;
  source: string | null;
  stale?: boolean;
  reason?: string | null;
  exchange?: string | null;
  provider_symbol?: string | null;
  price_unit?: string | null;
  benchmark?: string | null;
  freshness_seconds?: number | null;
  expected_currency?: string | null;
  metadata?: { price_unit?: string | null; benchmark?: string | null; venue?: string | null };
};

export type FiveMarketData = {
  generated_at: string | null;
  markets: Array<{
    market_group: string;
    market_status: string;
    headline: string;
    quotes: FiveMarketQuote[];
  }>;
  totals: { markets: number; quotes: number; usable: number; unavailable: number; stale: number };
};

const ALLOWED_STATUSES = new Set(["LIVE", "DELAYED", "HISTORICAL", "UNAVAILABLE"]);
const AMBIGUOUS_SYMBOLS = new Set(["WTI", "BRENT", "GOLD", "SILVER", "CRUDE", "CRUDEOIL"]);

export function isAmbiguousOrExcludedQuoteSymbol(symbol: string): boolean {
  const upper = symbol.trim().toUpperCase();
  if (!upper) return true;
  if (AMBIGUOUS_SYMBOLS.has(upper)) return true;
  if (upper.startsWith("MCX:") || upper.includes("MCX")) return true;
  return false;
}

/** Same provenance rules the server route and board already enforce. */
export function hasValidProvenance(quote: FiveMarketQuote): boolean {
  const status = quote.status?.toUpperCase();
  if (!status || !ALLOWED_STATUSES.has(status) || status === "UNAVAILABLE") return false;
  if (typeof quote.source !== "string" || !quote.source.trim()) return false;
  if (!quote.timestamp || !quote.retrieved_at) return false;
  const eventTime = Date.parse(quote.timestamp);
  const retrievedTime = Date.parse(quote.retrieved_at);
  if (!Number.isFinite(eventTime) || !Number.isFinite(retrievedTime) || retrievedTime < eventTime) return false;
  const price = quote.last ?? quote.price;
  if (typeof price !== "number" || !Number.isFinite(price) || price <= 0) return false;
  if (quote.stale) return false;
  if (isAmbiguousOrExcludedQuoteSymbol(quote.symbol)) return false;
  if (quote.expected_currency && quote.currency && quote.expected_currency.toUpperCase() !== quote.currency.toUpperCase()) {
    return false;
  }
  return true;
}

export function normalizeFiveMarketPayload(payload: any): FiveMarketData {
  const markets = (Array.isArray(payload?.markets) ? payload.markets : []).map((market: any) => ({
    market_group: typeof market?.market_group === "string" ? market.market_group : "unknown",
    market_status: typeof market?.market_status === "string" ? market.market_status : "unavailable",
    headline: typeof market?.headline === "string" ? market.headline : "",
    quotes: (Array.isArray(market?.quotes) ? market.quotes : []).map((raw: any) => {
      const quote: FiveMarketQuote = {
        symbol: typeof raw?.symbol === "string" ? raw.symbol : "",
        name: typeof raw?.name === "string" ? raw.name : "",
        market_group: typeof raw?.market_group === "string" ? raw.market_group : market?.market_group ?? "unknown",
        currency: typeof raw?.currency === "string" ? raw.currency : "",
        last: raw?.last ?? raw?.price ?? null,
        price: raw?.price ?? raw?.last ?? null,
        change_pct: typeof raw?.change_pct === "number" && Number.isFinite(raw.change_pct) ? raw.change_pct : null,
        timestamp: raw?.timestamp ?? raw?.event_at ?? null,
        event_at: raw?.event_at ?? raw?.timestamp ?? null,
        retrieved_at: raw?.retrieved_at ?? null,
        status: typeof raw?.status === "string" ? raw.status.toUpperCase() : "UNAVAILABLE",
        source: raw?.source ?? null,
        stale: raw?.stale === true,
        reason: raw?.reason ?? null,
        exchange: raw?.exchange ?? raw?.metadata?.venue ?? null,
        provider_symbol: raw?.provider_symbol ?? null,
        price_unit: raw?.price_unit ?? raw?.metadata?.price_unit ?? null,
        benchmark: raw?.benchmark ?? raw?.metadata?.benchmark ?? null,
        freshness_seconds: typeof raw?.freshness_seconds === "number" && Number.isFinite(raw.freshness_seconds) ? raw.freshness_seconds : null,
        expected_currency: typeof raw?.expected_currency === "string" ? raw.expected_currency : null,
      };
      if (!hasValidProvenance(quote)) {
        const failReason = quote.reason
          ?? (isAmbiguousOrExcludedQuoteSymbol(quote.symbol)
            ? "Ambiguous alias or unverified MCX contract conversion excluded"
            : quote.expected_currency && quote.currency && quote.expected_currency.toUpperCase() !== quote.currency.toUpperCase()
              ? `Currency/unit mismatch: expected ${quote.expected_currency}, got ${quote.currency}`
              : quote.stale
                ? "Quote is stale; refusing to present as current"
                : "Provider provenance validation failed");
        return { ...quote, status: "UNAVAILABLE", source: null, last: null, price: null, change_pct: null, stale: quote.stale === true, reason: failReason };
      }
      return quote;
    }),
  }));
  const all = markets.flatMap((m: { quotes: FiveMarketQuote[] }) => m.quotes);
  const usable = all.filter((q: FiveMarketQuote) => q.status !== "UNAVAILABLE").length;
  const staleCount = all.filter((q: FiveMarketQuote) => q.stale === true).length;
  return {
    generated_at: typeof payload?.generated_at === "string" ? payload.generated_at : null,
    markets: markets.map((m: any) => ({
      ...m,
      market_status: m.quotes.some((q: FiveMarketQuote) => q.status !== "UNAVAILABLE") ? m.market_status : "unavailable",
    })),
    totals: {
      markets: markets.length,
      quotes: all.length,
      usable,
      unavailable: all.length - usable,
      stale: staleCount,
    },
  };
}

export function usableQuotes(data: FiveMarketData | null): FiveMarketQuote[] {
  if (!data) return [];
  return data.markets.flatMap((m) => m.quotes).filter((q) => q.status !== "UNAVAILABLE" && q.last !== null);
}

const GROUP_TO_MARKET_KEY: Record<string, MarketKey> = {
  us: "us",
  india: "india",
  forex: "forex",
  crypto: "crypto",
};
const COMMODITY_SYMBOL_TO_KEY: Record<string, MarketKey> = {
  XAUUSD: "gold",
  XAGUSD: "silver",
  XTIUSD: "crude",
};

/**
 * Map validated quotes to the InstrumentView shape the strip/watchlist
 * already render. Only provider-supplied fields carry data: price,
 * currency and change % come from the provider; prevClose is arithmetic
 * on the provider's own change %. dayHigh/dayLow/volume are NOT supplied
 * by five-market quotes, so they are set equal to price / 0 and must
 * never be rendered as observations (current renderers don't).
 */
export function quotesToInstruments(quotes: FiveMarketQuote[]): InstrumentView[] {
  return quotes.map((quote, index) => {
    const market: MarketKey =
      quote.market_group === "commodities"
        ? (COMMODITY_SYMBOL_TO_KEY[quote.symbol] ?? "gold")
        : (GROUP_TO_MARKET_KEY[quote.market_group] ?? "crypto");
    const price = quote.last ?? 0;
    const changePct = quote.change_pct ?? 0;
    const prevClose = changePct > -100 ? price / (1 + changePct / 100) : price;
    return {
      id: index + 1,
      symbol: quote.symbol,
      name: quote.name,
      market,
      kind: quote.status,
      currency: quote.currency,
      unit: quote.price_unit ?? quote.currency,
      decimals: 2,
      price,
      prevClose,
      dayHigh: price,
      dayLow: price,
      volume: 0,
      change: price - prevClose,
      changePct,
      sparkline: [],
    };
  });
}

export type DerivedConnection = "available" | "unavailable" | "offline" | "stale";

/**
 * Market-data connection derives from validated provider quotes first;
 * the agent/snapshot pipeline being down must not black out real prices.
 */
export function deriveConnection(opts: {
  usableCount: number;
  fiveMarketFetchFailed: boolean;
  snapshotUnavailable: boolean;
}): DerivedConnection {
  if (opts.usableCount > 0) return "available";
  if (opts.fiveMarketFetchFailed) return "offline";
  return "unavailable";
}
