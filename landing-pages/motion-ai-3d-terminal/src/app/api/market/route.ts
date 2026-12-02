import { loadSnapshot } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

/**
 * Returns only database-backed snapshots. The current database engine marks
 * its output as database-simulated, not provider-backed market data, so it is
 * rejected here rather than presented as operational quotes.
 */
export async function GET() {
  try {
    const { snapshot, demo, reason } = await loadSnapshot();

    if (demo) {
      return Response.json(
        {
          status: "unavailable",
          operational: false,
          dataOrigin: "unavailable",
          reason: reason ?? "database unavailable",
        },
        {
          status: 503,
          headers: {
            "Cache-Control": "no-store, max-age=0",
            "Retry-After": "15",
          },
        },
      );
    }

    if (snapshot.dataOrigin !== "provider-live" && snapshot.dataOrigin !== "provider-delayed") {
      return Response.json(
        {
          status: "unavailable",
          operational: false,
          dataOrigin: snapshot.dataOrigin,
          reason: "No verified provider-backed market feed is connected.",
        },
        {
          status: 503,
          headers: {
            "Cache-Control": "no-store, max-age=0",
            "Retry-After": "15",
          },
        },
      );
    }

    return Response.json(
      {
        ...snapshot,
        status: "available",
        operational: true,
      },
      { headers: { "Cache-Control": "no-store, max-age=0" } },
    );
  } catch {
    return Response.json(
      {
        status: "unavailable",
        operational: false,
        dataOrigin: "unavailable",
        reason: "Market data service is temporarily unavailable.",
      },
      {
        status: 503,
        headers: {
          "Cache-Control": "no-store, max-age=0",
          "Retry-After": "15",
        },
      },
    );
  }
}
