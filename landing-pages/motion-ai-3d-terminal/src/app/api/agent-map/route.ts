import { isDatabaseConfigured, withDatabaseTimeout } from "@/db";
import { getAgentMapSnapshot } from "@/lib/agentMap";

export const dynamic = "force-dynamic";

const NO_STORE = { headers: { "Cache-Control": "no-store" } };

export async function GET() {
  if (!isDatabaseConfigured()) {
    return Response.json(
      {
        error: "agent_map_database_unavailable",
        dataOrigin: "unavailable",
        message: "The 550-agent map requires the configured application database; synthetic fallback records are not returned.",
      },
      { status: 503, ...NO_STORE },
    );
  }

  try {
    const snapshot = await withDatabaseTimeout(getAgentMapSnapshot());
    return Response.json(snapshot, NO_STORE);
  } catch (error) {
    console.warn(
      "agent map snapshot unavailable:",
      error instanceof Error ? error.message : error,
    );
    return Response.json(
      {
        error: "agent_map_snapshot_failed",
        dataOrigin: "unavailable",
        message: "A complete agent map snapshot could not be verified.",
      },
      { status: 503, ...NO_STORE },
    );
  }
}
