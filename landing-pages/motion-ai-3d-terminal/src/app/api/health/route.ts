import { sql } from "drizzle-orm";
import { db, isDatabaseConfigured, withDatabaseTimeout } from "@/db";

export const dynamic = "force-dynamic";

/**
 * Reports database connectivity separately from verified market-data
 * availability. A connected database is not evidence of provider observations.
 *
 * 200 = database reachable.
 * 503 = database unconfigured or unreachable.
 *
 * The terminal remains in an explicit provider-unavailable state in every case;
 * no database row is promoted to a market observation without provenance.
 * No secrets are exposed by this endpoint.
 */
async function probe() {
  if (!isDatabaseConfigured()) {
    return {
      ok: false,
      database: "unconfigured" as const,
      dataOrigin: "provider-unavailable" as const,
      agents: { ready: false, source: "unavailable" as const, count: 0 },
      detail:
        "DATABASE_URL is not configured. Verified market observations and agent telemetry are unavailable.",
      remediation:
        "Connect an approved data provider and configure its documented credentials before enabling data ingestion.",
    };
  }

  try {
    await withDatabaseTimeout(db.execute(sql`select 1`));
    return {
      ok: true,
      database: "connected" as const,
      dataOrigin: "provider-unavailable" as const,
      agents: { ready: false, source: "unavailable" as const, count: 0 },
      detail:
        "Database connectivity is available; provider-validated market observations are not connected.",
    };
  } catch (error) {
    // Log diagnostic detail server-side; return only a fixed, non-sensitive reason.
    console.warn(
      "database health probe failed:",
      error instanceof Error ? error.message : error,
    );
    return {
      ok: false,
      database: "unavailable" as const,
      dataOrigin: "provider-unavailable" as const,
      agents: { ready: false, source: "unavailable" as const, count: 0 },
      detail:
        "Database connection failed. Verified market observations remain unavailable.",
      remediation:
        "Check database connectivity and provider configuration. No secrets are exposed by this endpoint.",
    };
  }
}

export async function GET() {
  const result = await probe();
  return Response.json(result, {
    status: result.ok ? 200 : 503,
    headers: { "Cache-Control": "no-store" },
  });
}
