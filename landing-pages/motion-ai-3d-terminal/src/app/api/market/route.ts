import { loadSnapshot } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

type ProviderBackedOrigin = "provider-live" | "provider-delayed";

function isProviderBackedOrigin(origin: string): origin is ProviderBackedOrigin {
  return origin === "provider-live" || origin === "provider-delayed";
}

/**
 * Returns only provider-backed snapshots. Demo and database-simulated data
 * remain unavailable on the operational market endpoint.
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

    if (!isProviderBackedOrigin(snapshot.dataOrigin)) {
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
