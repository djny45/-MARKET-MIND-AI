import { fetchAgentProposals, reviewAgentProposal } from "../../../../lib/agentTelemetry";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const workerId = new URL(request.url).searchParams.get("workerId") ?? "";
  const data = await fetchAgentProposals(workerId, process.env, fetch, request.signal);
  return Response.json(data, {
    status: 200,
    headers: { "Cache-Control": "no-store" },
  });
}

export async function POST(request: Request) {
  const body = (await request.json().catch(() => null)) as Record<string, unknown> | null;
  if (!body) {
    return Response.json({ ok: false, reason: "invalid_json" }, { status: 400 });
  }
  const proposalId = typeof body.proposalId === "string" ? body.proposalId : "";
  const decision = body.decision === "approved" || body.decision === "rejected" ? body.decision : null;
  const reviewer = typeof body.reviewer === "string" ? body.reviewer : "terminal_operator";
  const reviewNote = typeof body.reviewNote === "string" ? body.reviewNote : "";
  if (!decision) {
    return Response.json({ ok: false, reason: "invalid_decision" }, { status: 400 });
  }
  const result = await reviewAgentProposal(proposalId, decision, reviewer, reviewNote, process.env, fetch);
  return Response.json(result, {
    status: result.ok ? 200 : 502,
    headers: { "Cache-Control": "no-store" },
  });
}
