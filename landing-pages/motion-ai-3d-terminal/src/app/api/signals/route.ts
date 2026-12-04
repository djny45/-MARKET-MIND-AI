import { isDatabaseConfigured, withDatabaseTimeout } from "@/db";
import { getRecentSignals } from "@/lib/engine";

export const dynamic = "force-dynamic";

const NO_STORE = { headers: { "Cache-Control": "no-store" } };

export async function GET(request: Request) {
  const url = new URL(request.url);
  const limit = Math.min(80, Math.max(1, Number(url.searchParams.get("limit") ?? "24") || 24));

  if (!isDatabaseConfigured()) {
    return Response.json({ signals: [], available: false, reason: "verified research signals unavailable" }, { ...NO_STORE, status: 503 });
  }

  try {
    const signals = await withDatabaseTimeout(getRecentSignals(limit));
    return Response.json({ signals: [], available: false, reason: "verified signal provenance is not yet implemented" }, NO_STORE);
  } catch (error) {
    console.warn("research signals unavailable:", error instanceof Error ? error.message : error);
    return Response.json({ signals: [], available: false, reason: "verified research signals unavailable" }, { ...NO_STORE, status: 503 });
  }
}
