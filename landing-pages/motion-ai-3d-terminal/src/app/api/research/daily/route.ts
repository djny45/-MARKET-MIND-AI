import { backendJsonResponse, getBackendJson } from "../../../../lib/backendResearch.ts";

export const dynamic = "force-dynamic";

type CycleRow = { cycle_id?: unknown };

/**
 * Read-only daily intelligence view: existing cycle status plus the latest
 * archived per-market reports and their quality/provenance context.
 */
export async function GET() {
  const status = await getBackendJson("/api/daily/status");
  if (!status.ok) return backendJsonResponse(status);

  const statusPayload = status.payload as { latest_cycles?: unknown };
  const latest = Array.isArray(statusPayload.latest_cycles)
    ? statusPayload.latest_cycles as CycleRow[]
    : [];
  const cycleId = typeof latest[0]?.cycle_id === "string"
    ? latest[0].cycle_id
    : null;

  let archive: unknown = null;
  let archiveError: string | null = null;
  if (cycleId) {
    const result = await getBackendJson("/api/daily/archive", {
      cycle_id: cycleId,
      limit: "20",
      include_reports: "true",
    });
    if (result.ok) archive = result.payload;
    else {
      const payload = result.payload as { detail?: unknown } | null;
      archiveError = typeof payload?.detail === "string"
        ? payload.detail
        : `Daily archive returned HTTP ${result.status}`;
    }
  }

  return Response.json(
    {
      status: status.payload,
      archive,
      archive_error: archiveError,
      execution: { broker_execution: false, real_money: false },
    },
    { headers: { "Cache-Control": "no-store" } },
  );
}