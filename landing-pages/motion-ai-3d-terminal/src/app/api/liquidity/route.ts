import {
  ALLOWED_INTERVALS,
  DEFAULT_INTERVAL,
} from "../../../lib/researchBars.ts";

export const dynamic = "force-dynamic";

const TIMEOUT_MS = 8000;

/**
 * Server-side proxy for the backend liquidity snapshot. The browser receives
 * only provider-attributed observations; it never receives backend tokens.
 */
export async function GET(request: Request) {
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  if (!base) {
    return Response.json(
      { status: "unavailable", detail: "MARKET_MIND_API_URL is not configured" },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  }

  const url = new URL(request.url);
  const symbol = (url.searchParams.get("symbol") ?? "BTCUSDT").trim().toUpperCase();
  const marketGroup = (url.searchParams.get("market_group") ?? "crypto").trim().toLowerCase();
  const interval = url.searchParams.get("interval") ?? DEFAULT_INTERVAL;
  if (!/^[A-Z0-9]{2,10}(?:\/[A-Z0-9]{2,10})?$/.test(symbol)) {
    return Response.json({ detail: "Invalid symbol" }, { status: 400 });
  }
  if (!["us", "india", "forex", "crypto", "commodities"].includes(marketGroup)) {
    return Response.json({ detail: "Unsupported market_group" }, { status: 400 });
  }
  if (!ALLOWED_INTERVALS.has(interval)) {
    return Response.json({ detail: "Unsupported interval" }, { status: 400 });
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const headers: Record<string, string> = { Accept: "application/json" };
    const token = process.env.MARKET_MIND_API_TOKEN?.trim();
    if (token) headers.Authorization = `Bearer ${token}`;

    const query = new URLSearchParams({
      symbol,
      market_group: marketGroup,
      depth_levels: "20",
      heatmap_bins: "12",
      price_tick: marketGroup === "crypto" ? "0.5" : "1",
    });
    const upstream = await fetch(`${base}/api/research/liquidity/snapshot?${query}`, {
      headers,
      cache: "no-store",
      signal: controller.signal,
    });
    const payload = await upstream.json().catch(() => null);
    if (!upstream.ok) {
      const detail = payload && typeof payload.detail === "string"
        ? payload.detail
        : `Liquidity API returned HTTP ${upstream.status}`;
      return Response.json(
        { status: "unavailable", detail },
        { status: upstream.status, headers: { "Cache-Control": "no-store" } },
      );
    }
    return Response.json(payload, {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const detail = error instanceof Error && error.name === "AbortError"
      ? "Liquidity API request timed out"
      : "Liquidity API is unreachable";
    return Response.json(
      { status: "unavailable", detail },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  } finally {
    clearTimeout(timer);
  }
}
