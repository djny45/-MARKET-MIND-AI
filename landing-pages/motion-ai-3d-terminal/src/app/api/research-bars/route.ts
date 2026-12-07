import { readResearchBars, parseSymbols } from "@/lib/researchBars";

export const dynamic = "force-dynamic";

/**
 * Read-only server proxy to the authenticated backend historical-bars API.
 * Historical observations remain HISTORICAL and are not displayed as live.
 */
export async function GET(request: Request) {
  const url = new URL(request.url);
  const symbols = parseSymbols(url.searchParams.get("symbols"));
  const interval = url.searchParams.get("interval") ?? "4h";
  // Ordinary reads must never trigger provider ingestion. Refresh is an
  // explicit operator action only.
  const refresh = url.searchParams.get("refresh") === "true";
  const result = await readResearchBars(symbols, interval, refresh);
  // Endpoint health and data availability are separate: an unconfigured
  // backend is a successful, explicit unavailable observation, not HTTP failure.
  return Response.json(result, {
    status: 200,
    headers: { "Cache-Control": "no-store" },
  });
}
