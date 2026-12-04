export const dynamic = "force-dynamic";

export async function GET(_request: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  const agentId = Number(id);
  if (!Number.isInteger(agentId) || agentId <= 0) {
    return Response.json({ error: "invalid_agent_id" }, { status: 400 });
  }
  return Response.json(
    { error: "verified_agent_records_unavailable" },
    { status: 503, headers: { "Cache-Control": "no-store" } },
  );
}
