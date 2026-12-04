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
  const refresh = url.searchParams.get("refresh") !== "false";
  const result = await readResearchBars(symbols, interval, refresh);
  // Endpoint health and data availability are separate: an unconfigured
  // backend is a successful, explicit unavailable observation, not HTTP failure.
  return Response.json(result, {
    status: 200,
    headers: { "Cache-Control": "no-store" },
  });
}
