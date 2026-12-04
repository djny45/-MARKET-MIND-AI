import { isDatabaseConfigured, withDatabaseTimeout } from "@/db";
import { listAgents } from "@/lib/engine";

export const dynamic = "force-dynamic";

const NO_STORE = { headers: { "Cache-Control": "no-store" } };

export async function GET(request: Request) {
  if (!isDatabaseConfigured()) {
    return Response.json({ items: [], total: 0, unavailable: true, reason: "Agent records are unavailable" }, { ...NO_STORE, status: 503 });
  }
  const url = new URL(request.url);
  const query = {
    q: url.searchParams.get("q") ?? undefined,
    focus: url.searchParams.get("focus") ?? undefined,
    status: url.searchParams.get("status") ?? undefined,
    sort: url.searchParams.get("sort") ?? undefined,
    page: Number(url.searchParams.get("page") ?? "1") || 1,
    perPage: Number(url.searchParams.get("perPage") ?? "12") || 12,
  };
  try {
    const result = await withDatabaseTimeout(listAgents(query));
    return Response.json({ ...result, unavailable: false }, NO_STORE);
  } catch (error) {
    console.warn("Agent directory unavailable:", error instanceof Error ? error.message : error);
    return Response.json({ items: [], total: 0, unavailable: true, reason: "Agent records are unavailable" }, { ...NO_STORE, status: 503 });
  }
}
