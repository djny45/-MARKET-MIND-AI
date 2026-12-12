import { findAgentView, loadAgentViews } from "../../../../lib/agentRegistry";

export const dynamic = "force-dynamic";

/** Single template-profile lookup by numeric id or worker_NNN callsign. */
export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const { views, dataOrigin } = await loadAgentViews();
  const agent = findAgentView(views, decodeURIComponent(id));
  if (!agent) {
    return Response.json(
      { error: "agent_not_found", reason: "No template profile matches this id" },
      { status: 404, headers: { "Cache-Control": "no-store" } },
    );
  }
  return Response.json(
    { ...agent, dataOrigin },
    { headers: { "Cache-Control": "no-store" } },
  );
}
