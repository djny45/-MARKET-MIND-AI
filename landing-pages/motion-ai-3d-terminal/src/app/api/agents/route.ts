import { loadAgentViews, queryAgents } from "../../../lib/agentRegistry";

export const dynamic = "force-dynamic";

/**
 * Read-only agent directory over the verified template registry.
 * Profiles are templates on one shared inference core: accuracy/P&L are
 * null (not measured) and status is "template" — nothing here claims
 * independent execution or performance.
 */
export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const { views, dataOrigin } = await loadAgentViews();
  const result = queryAgents(views, {
    q: params.get("q"),
    focus: params.get("focus"),
    status: params.get("status"),
    sort: params.get("sort"),
    page: params.get("page"),
    perPage: params.get("perPage"),
  }, dataOrigin);
  return Response.json(result, { headers: { "Cache-Control": "no-store" } });
}
