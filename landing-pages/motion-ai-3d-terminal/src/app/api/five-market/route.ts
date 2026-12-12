import { fetchDirectFiveMarket } from "../../../lib/directQuotes";

export const dynamic = "force-dynamic";

const TIMEOUT_MS = 8000;

/**
 * Server-side, read-only proxy for the normalized five-market research board.
 * Provider credentials and backend tokens never enter the browser bundle.
 *
 * Source order: the configured research backend when it returns usable
 * provenance-valid quotes; otherwise the direct public-provider bridge
 * (Binance public spot + Yahoo Finance chart, keyless, server-side).
 * Either way every quote passes the same provenance validation below —
 * a quote without source, timestamps, or a positive finite price is
 * downgraded to UNAVAILABLE, never displayed as a real price.
 */
type UpstreamPayload = {
  markets?: Array<{
    market_group?: string;
    market_status?: string;
    headline?: string;
    quotes?: Array<Record<string, unknown>>;
    [key: string]: unknown;
  }>;
  generated_at?: unknown;
  [key: string]: unknown;
};

function validatePayload(payload: UpstreamPayload) {
  const allowedStatuses = new Set(["LIVE", "DELAYED", "HISTORICAL", "UNAVAILABLE"]);
  const validatedMarkets = Array.isArray(payload?.markets) ? payload.markets.map((market) => {
    const quotes = Array.isArray(market.quotes) ? market.quotes.map((raw) => {
      const quote = raw as Record<string, unknown>;
      const status = typeof quote.status === "string" ? quote.status.toUpperCase() : "UNAVAILABLE";
      const source = typeof quote.source === "string" && quote.source.trim() ? quote.source : null;
      const eventAt = typeof quote.timestamp === "string" ? quote.timestamp :
        typeof quote.event_at === "string" ? quote.event_at : null;
      const retrievedAt = typeof quote.retrieved_at === "string" ? quote.retrieved_at : null;
      const eventMs = eventAt ? Date.parse(eventAt) : Number.NaN;
      const retrievedMs = retrievedAt ? Date.parse(retrievedAt) : Number.NaN;
      const price = typeof quote.last === "number" ? quote.last :
        typeof quote.price === "number" ? quote.price : null;
      const provenanceValid = allowedStatuses.has(status)
        && status !== "UNAVAILABLE"
        && Boolean(source)
        && Number.isFinite(eventMs)
        && Number.isFinite(retrievedMs)
        && retrievedMs >= eventMs
        && typeof price === "number"
        && Number.isFinite(price)
        && price > 0
        && quote.stale !== true;
      return {
        ...quote,
        status: provenanceValid ? status : "UNAVAILABLE",
        source: provenanceValid ? source : null,
        timestamp: eventAt,
        retrieved_at: retrievedAt,
        last: provenanceValid ? price : null,
        price: provenanceValid ? price : null,
        change_pct: provenanceValid && typeof quote.change_pct === "number" && Number.isFinite(quote.change_pct) ? quote.change_pct : null,
        reason: provenanceValid ? (typeof quote.reason === "string" ? quote.reason : null) : "Provider provenance validation failed",
      };
    }) : [];
    const usable = quotes.filter((quote) => quote.status !== "UNAVAILABLE").length;
    return {
      market_group: typeof market.market_group === "string" ? market.market_group : "unknown",
      // A board with no verified quotes must never advertise a positive state,
      // even when the upstream snapshot still does.
      market_status: usable === 0 ? "unavailable" :
        typeof market.market_status === "string" ? market.market_status : "unavailable",
      headline: typeof market.headline === "string" ? market.headline : "Provider status unavailable",
      adapter: market.adapter,
      quotes,
    };
  }) : [];
  // Totals are derived from the validated quotes, not forwarded from upstream:
  // a rejected quote must not be counted as usable just because upstream did.
  const allQuotes = validatedMarkets.flatMap((market) => market.quotes);
  const usableCount = allQuotes.filter((quote) => quote.status !== "UNAVAILABLE").length;
  const totals = {
    markets: validatedMarkets.length,
    quotes: allQuotes.length,
    usable: usableCount,
    unavailable: allQuotes.length - usableCount,
    stale: 0, // Stale observations are downgraded to UNAVAILABLE above.
  };
  return {
    generated_at: typeof payload?.generated_at === "string" ? payload.generated_at : null,
    markets: validatedMarkets,
    totals,
    usableCount,
  };
}

export async function GET() {
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  let upstreamDetail = "MARKET_MIND_API_URL is not configured";

  if (base) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
    try {
      const headers: Record<string, string> = { Accept: "application/json" };
      const token = process.env.MARKET_MIND_API_TOKEN?.trim();
      if (token) headers.Authorization = `Bearer ${token}`;
      const upstream = await fetch(`${base}/api/terminal/five-market`, {
        method: "GET",
        headers,
        cache: "no-store",
        redirect: "error",
        signal: controller.signal,
      });
      if (!upstream.ok) {
        upstreamDetail = `Research API returned HTTP ${upstream.status}`;
      } else {
        const payload = await upstream.json() as UpstreamPayload;
        const validated = validatePayload(payload);
        if (validated.usableCount > 0) {
          return Response.json(
            { generated_at: validated.generated_at, markets: validated.markets, totals: validated.totals },
            { headers: { "Cache-Control": "no-store" } },
          );
        }
        upstreamDetail = "Research API returned no usable provider quotes";
      }
    } catch (error) {
      upstreamDetail = error instanceof Error && error.name === "AbortError"
        ? "Research API request timed out"
        : "Research API is unreachable";
    } finally {
      clearTimeout(timer);
    }
  }

  // Direct public-provider fallback: keyless Binance/Yahoo fetches made
  // server-side by this route only. Same provenance validation applies.
  try {
    const direct = await fetchDirectFiveMarket();
    const validated = validatePayload(direct as UpstreamPayload);
    return Response.json(
      {
        generated_at: validated.generated_at,
        markets: validated.markets,
        totals: validated.totals,
        source: "direct-public-providers",
        upstream_detail: upstreamDetail,
      },
      { headers: { "Cache-Control": "no-store" } },
    );
  } catch {
    return Response.json(
      { status: "unavailable", detail: upstreamDetail, markets: [] },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  }
}
