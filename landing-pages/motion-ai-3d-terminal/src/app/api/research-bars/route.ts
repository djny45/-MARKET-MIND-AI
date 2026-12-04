import { readResearchBars, parseSymbols } from "@/lib/researchBars";

export const dynamic = "force-dynamic";

/**
 * Read-only server proxy to the authenticated backend historical-bars API.
 * Historical observations remain HISTORICAL and are not displayed as live.
 */
export async function GET(request: Request) {
  const url = new URL(request.url);
  const symbols = parseSymbols(url.searchParams.get("symbols"));
  const interval = url.searchParams.get("interval") ?? "15m";
  const refresh = url.searchParams.get("refresh") === "true";
  const result = await readResearchBars(symbols, interval, refresh);
  return Response.json(result, {
    status: result.available ? 200 : 503,
    headers: { "Cache-Control": "no-store" },
  });
}
