import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";
const TIMEOUT_MS = 8000;

/** Read-only server proxy; backend resolves only allowlisted skill IDs. */
export async function GET(
  _request: Request,
  context: { params: Promise<{ skillId: string }> },
) {
  const { skillId } = await context.params;
  if (!/^[a-z0-9][a-z0-9-]{0,95}$/.test(skillId)) {
    return NextResponse.json({ detail: "Invalid skill identifier" }, { status: 400 });
  }
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  if (!base) {
    return NextResponse.json({ detail: "MARKET_MIND_API_URL is not configured" }, {
      status: 503, headers: { "Cache-Control": "no-store" },
    });
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const headers: Record<string, string> = { Accept: "application/json" };
    const token = process.env.MARKET_MIND_API_TOKEN?.trim();
    if (token) headers.Authorization = `Bearer ${token}`;
    const upstream = await fetch(`${base}/api/skills/${encodeURIComponent(skillId)}`, {
      method: "GET", headers, cache: "no-store", signal: controller.signal,
    });
    const payload = await upstream.json().catch(() => null);
    return NextResponse.json(payload ?? { detail: "Invalid skill response" }, {
      status: upstream.ok ? 200 : upstream.status,
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const detail = error instanceof Error && error.name === "AbortError"
      ? "Skill API request timed out"
      : "Skill API is unreachable";
    return NextResponse.json({ detail }, {
      status: 503, headers: { "Cache-Control": "no-store" },
    });
  } finally {
    clearTimeout(timer);
  }
}
