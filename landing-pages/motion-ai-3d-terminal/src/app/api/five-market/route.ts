import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

const TIMEOUT_MS = 8000;

/**
 * Server-side, read-only proxy for the normalized five-market research board.
 * Provider credentials and backend tokens never enter the browser bundle.
 */
export async function GET(request: Request) {
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  if (!base) {
    return NextResponse.json(
      { status: "unavailable", detail: "MARKET_MIND_API_URL is not configured", markets: [] },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  }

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
      signal: controller.signal,
    });
    const payload = await upstream.json().catch(() => null);
    if (!upstream.ok) {
      return NextResponse.json(
        { status: "unavailable", detail: `Research API returned HTTP ${upstream.status}`, markets: [] },
        { status: upstream.status, headers: { "Cache-Control": "no-store" } },
      );
    }
    return NextResponse.json(payload, {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const detail = error instanceof Error && error.name === "AbortError"
      ? "Research API request timed out"
      : "Research API is unreachable";
    return NextResponse.json(
      { status: "unavailable", detail, markets: [] },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  } finally {
    clearTimeout(timer);
  }
}
