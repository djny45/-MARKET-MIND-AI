import { fetchKeylessReads, type KeylessReadings } from "@/lib/keyless";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  try {
    const readings = await fetchKeylessReads(request.signal);
    return Response.json(readings, { headers: { "Cache-Control": "no-store" } });
  } catch {
    const fallback: KeylessReadings = {
      generatedAt: new Date().toISOString(),
      usdinr: null,
      btcInr: null,
      ethInr: null,
      btc1m: null,
      extras: [],
      errors: ["keyless reads failed"],
    };
    return Response.json(fallback, { status: 502, headers: { "Cache-Control": "no-store" } });
  }
}
