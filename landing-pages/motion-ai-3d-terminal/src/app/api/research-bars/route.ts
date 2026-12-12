import { readResearchBars, parseSymbols } from "../../../lib/researchBars";
import { refreshAuthorized } from "../../../lib/operatorGate";

export const dynamic = "force-dynamic";

/**
 * Read-only server proxy to the authenticated backend historical-bars API.
 * Historical observations remain HISTORICAL and are not displayed as live.
 */
export async function GET(request: Request) {
  const url = new URL(request.url);
  const symbols = parseSymbols(url.searchParams.get("symbols"));
  const interval = url.searchParams.get("interval") ?? "4h";
  // Ordinary reads must never trigger provider ingestion. Refresh (which
  // POSTs to backend ingestion with the server token) is an explicit
  // operator action: fail closed with 403 unless the caller presents the
  // server-side operator token. Read-only refresh=false stays open.
  const refresh = url.searchParams.get("refresh") === "true";
  if (refresh && !refreshAuthorized(request.headers)) {
    return Response.json(
      {
        status: "unavailable",
        bars: [],
        errors: [
          "Provider refresh requires operator authorization (x-terminal-operator-token). Stored research bars remain available without refresh.",
        ],
      },
      { status: 403, headers: { "Cache-Control": "no-store" } },
    );
  }
  const result = await readResearchBars(symbols, interval, refresh);
  // Endpoint health and data availability are separate: an unconfigured
  // backend is a successful, explicit unavailable observation, not HTTP failure.
  return Response.json(result, {
    status: 200,
    headers: { "Cache-Control": "no-store" },
  });
}
