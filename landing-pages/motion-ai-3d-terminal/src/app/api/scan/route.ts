import { isDatabaseConfigured, withDatabaseTimeout } from "@/db";
import { runSwarmScan } from "@/lib/engine";

export const dynamic = "force-dynamic";
const NO_STORE = { headers: { "Cache-Control": "no-store" } };

export async function POST() {
  if (!isDatabaseConfigured()) return Response.json({ signals: [], consensus: [], unavailable: true }, { ...NO_STORE, status: 503 });
  try {
    const result = await withDatabaseTimeout(runSwarmScan(4));
    return Response.json({ ...result, unavailable: false }, NO_STORE);
  } catch {
    return Response.json({ signals: [], consensus: [], unavailable: true }, { ...NO_STORE, status: 503 });
  }
}
