import { fetchAgentTelemetry } from "../../../../lib/agentTelemetry";

export const dynamic = "force-dynamic";

/**
 * Read-only authenticated server proxy for real backend agent & supervisor
 * telemetry (/api/workers/telemetry). Fails closed to UNAVAILABLE and never
 * requests or returns simulated demo telemetry.
 */
export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const workerId = params.get("workerId");
  const department = params.get("department");
  const limitParam = params.get("limit");
  const parsedLimit = limitParam ? Number(limitParam) : 550;
  const limit = Number.isFinite(parsedLimit) ? parsedLimit : 550;

  const snapshot = await fetchAgentTelemetry(process.env, fetch, {
    workerId,
    department,
    limit,
    signal: request.signal,
  });

  return Response.json(snapshot, {
    status: 200,
    headers: { "Cache-Control": "no-store" },
  });
}
