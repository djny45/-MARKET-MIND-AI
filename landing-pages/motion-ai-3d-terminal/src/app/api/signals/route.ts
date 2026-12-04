import { isDatabaseConfigured, withDatabaseTimeout } from "@/db";
import { getRecentSignals } from "@/lib/engine";

export const dynamic = "force-dynamic";
const NO_STORE = { headers: { "Cache-Control": "no-store" } };

export async function GET(request: Request) {
  const limit = Math.min(80, Math.max(1, Number(new URL(request.url).searchParams.get("limit") ?? "24") || 24));
  if (!isDatabaseConfigured()) return Response.json({ signals: [], unavailable: true }, { ...NO_STORE, status: 503 });
  try {
    const signals = await withDatabaseTimeout(getRecentSignals(limit));
    return Response.json({ signals, unavailable: false }, NO_STORE);
  } catch {
    return Response.json({ signals: [], unavailable: true }, { ...NO_STORE, status: 503 });
  }
}
