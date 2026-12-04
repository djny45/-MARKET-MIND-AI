import { loadSnapshot } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

/**
 * Returns only database-backed terminal state. A missing/unavailable database
 * is an explicit service-unavailable response; synthetic demo data is never
 * substituted into the market presentation.
 */
export async function GET() {
  const { snapshot, demo, reason } = await loadSnapshot();
  if (demo) {
    return Response.json(
      {
        status: "unavailable",
        dataOrigin: "unavailable",
        detail: reason ?? "Market database is unavailable.",
        instruments: [],
        sessions: snapshot.sessions,
        consensus: [],
        agents: {
          total: 0, active: 0, scanning: 0, debating: 0, idle: 0, riskHold: 0,
          avgAccuracy: 0, totalSignals: 0, avgLatency: 0, byFocus: [], aggregatePnl: 0,
        },
        signals: [],
        leaderboard: [],
        asOf: new Date().toISOString(),
      },
      { status: 503, headers: { "Cache-Control": "no-store, max-age=0" } },
    );
  }
  return Response.json(snapshot, {
    headers: { "Cache-Control": "no-store, max-age=0" },
  });
}
