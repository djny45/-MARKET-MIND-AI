import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";
const TIMEOUT_MS = 8000;

/** Read-only server proxy for the backend's allowlisted research skill catalog. */
export async function GET() {
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  if (!base) {
    return NextResponse.json(
      { status: "unavailable", detail: "MARKET_MIND_API_URL is not configured", count: 0, skills: [] },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const headers: Record<string, string> = { Accept: "application/json" };
    const token = process.env.MARKET_MIND_API_TOKEN?.trim();
    if (token) headers.Authorization = `Bearer ${token}`;
    const upstream = await fetch(`${base}/api/skills`, {
      method: "GET", headers, cache: "no-store", signal: controller.signal,
    });
    const payload = await upstream.json().catch(() => null);
    if (!upstream.ok || !payload || !Array.isArray(payload.skills)) {
      return NextResponse.json(
        { status: "unavailable", detail: `Skill API returned HTTP ${upstream.status}`, count: 0, skills: [] },
        { status: upstream.ok ? 502 : upstream.status, headers: { "Cache-Control": "no-store" } },
      );
    }
    return NextResponse.json(payload, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    const detail = error instanceof Error && error.name === "AbortError"
      ? "Skill API request timed out"
      : "Skill API is unreachable";
    return NextResponse.json(
      { status: "unavailable", detail, count: 0, skills: [] },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  } finally {
    clearTimeout(timer);
  }
}
