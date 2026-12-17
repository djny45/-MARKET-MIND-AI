import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

const BASE = (process.env.MARKET_MIND_API_URL ?? "").replace(/\/$/, "");

export async function GET(request: Request) {
  const url = new URL(request.url);
  const from = url.searchParams.get("from") ?? url.searchParams.get("start") ?? "";
  const to = url.searchParams.get("to") ?? url.searchParams.get("end") ?? "";
  const params = new URLSearchParams({
    symbols: url.searchParams.get("symbols") ?? "",
    start: from,
    end: to,
    fallback: url.searchParams.get("fallback") ?? "1",
  });
  if (!BASE) {
    return NextResponse.json(
      { detail: "MARKET_MIND_API_URL is not configured; historical pipeline is unavailable" },
      { status: 502 },
    );
  }
  try {
    const upstream = await fetch(`${BASE}/api/market-data/history/tejhq?${params.toString()}`, {
      cache: "no-store",
    });
    const payload = await upstream.json().catch(() => ({ detail: "upstream returned non-JSON" }));
    if (!upstream.ok) {
      return NextResponse.json(payload, { status: upstream.status });
    }
    return NextResponse.json(payload, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ detail: "historical backend unreachable" }, { status: 502 });
  }
}