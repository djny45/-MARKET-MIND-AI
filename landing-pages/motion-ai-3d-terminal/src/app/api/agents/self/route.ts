import { fetchAgentSelfModel } from "../../../../lib/agentTelemetry";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const workerId = new URL(request.url).searchParams.get("workerId") ?? "";
  const model = await fetchAgentSelfModel(workerId, process.env, fetch, request.signal);
  return Response.json(model, {
    status: 200,
    headers: { "Cache-Control": "no-store" },
  });
}
