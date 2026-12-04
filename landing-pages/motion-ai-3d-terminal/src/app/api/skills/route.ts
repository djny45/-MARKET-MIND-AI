import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";
const TIMEOUT_MS = 8000;
const PAGE_SIZE = 100;
const MAX_SKILLS = 550;

/** Read-only server proxy for the backend's paginated allowlisted skill catalog. */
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

    const fetchPage = async (page: number) => {
      const url = new URL("/api/skills", base);
      url.searchParams.set("page", String(page));
      url.searchParams.set("limit", String(PAGE_SIZE));
      const response = await fetch(url, {
        method: "GET",
        headers,
        cache: "no-store",
        signal: controller.signal,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok || !payload || !Array.isArray(payload.skills)) {
        throw new Error(`Skill API page ${page} returned HTTP ${response.status}`);
      }
      if (
        !Number.isInteger(payload.count) ||
        payload.count < 0 ||
        !Number.isInteger(payload.page) ||
        payload.page !== page ||
        !Number.isInteger(payload.limit) ||
        payload.limit < 1
      ) {
        throw new Error(`Skill API page ${page} returned invalid pagination metadata`);
      }
      return payload as {
        status?: string;
        count: number;
        page: number;
        limit: number;
        skills: Array<Record<string, unknown> & { id: string }>;
        catalogue?: string;
        execution?: Record<string, unknown>;
      };
    };

    const first = await fetchPage(1);
    const expectedCount = first.count;
    if (expectedCount > MAX_SKILLS) {
      throw new Error("Skill catalog exceeds the terminal's configured safety limit");
    }
    const pageCount = Math.max(1, Math.ceil(expectedCount / first.limit));
    const remaining = await Promise.all(
      Array.from({ length: pageCount - 1 }, (_, index) => fetchPage(index + 2)),
    );
    const pages = [first, ...remaining];
    const skills = pages.flatMap((page) => page.skills);
    const ids = new Set(skills.map((skill) => skill.id));
    if (
      skills.length !== expectedCount ||
      ids.size !== skills.length ||
      pages.some((page) => page.count !== expectedCount)
    ) {
      throw new Error("Skill catalog pagination was incomplete or contained duplicate IDs");
    }

    return NextResponse.json(
      {
        status: first.status ?? "available",
        count: skills.length,
        skills,
        catalogue: first.catalogue,
        execution: first.execution,
      },
      { headers: { "Cache-Control": "no-store" } },
    );
  } catch (error) {
    const detail = error instanceof Error && error.name === "AbortError"
      ? "Skill API request timed out"
      : error instanceof Error
        ? error.message
        : "Skill API is unreachable";
    return NextResponse.json(
      { status: "unavailable", detail, count: 0, skills: [] },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  } finally {
    clearTimeout(timer);
  }
}
