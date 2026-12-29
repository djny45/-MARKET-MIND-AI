import { listTemplateWorkers } from "../../../lib/agentRegistry";
import {
  validateAgentRoster,
  type AgentMapNode,
  type AgentMapResponse,
  type AgentProvenance,
} from "../../../lib/agentNetwork3d";

export const dynamic = "force-dynamic";

/**
 * Honest /api/agent-map contract for the 3D 550-agent finance network (Issue #144).
 *
 * - Always exposes all 550 stable agent identities (worker_001..worker_550).
 * - Reconciles live runtime state from MARKET_MIND_API_URL (/api/workers/telemetry)
 *   when configured; otherwise marks provenance honestly as "unavailable".
 * - Never labels simulated data as live and never invents agent-to-agent control links.
 */
export async function GET(request: Request) {
  const retrievedAt = new Date().toISOString();
  const templates = listTemplateWorkers();

  const runtimeById = new Map<
    string,
    { status: string; taskCount: number; lastHeartbeatAt: string | null; skills: string[] }
  >();
  let provenance: AgentProvenance = "unavailable";
  let reason: string | undefined = "backend_unconfigured";

  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "") ?? "";
  if (base) {
    try {
      const headers: Record<string, string> = { Accept: "application/json" };
      const token = process.env.MARKET_MIND_API_TOKEN?.trim();
      if (token) headers.Authorization = `Bearer ${token}`;
      const res = await fetch(`${base}/api/workers/telemetry?limit=550`, {
        headers,
        cache: "no-store",
        redirect: "error",
        signal: request.signal,
      });
      if (res.ok) {
        const body = (await res.json().catch(() => null)) as Record<string, unknown> | null;
        if (body && body.demo_mode !== true && body.telemetry_status !== "DEMO_SIMULATED") {
          const list = Array.isArray(body.agents) ? body.agents : [];
          for (const item of list) {
            if (!item || typeof item !== "object") continue;
            const rec = item as Record<string, unknown>;
            const idObj = rec.roster_identity as Record<string, unknown> | undefined;
            const ot = rec.operational_telemetry as Record<string, unknown> | undefined;
            const wid = typeof idObj?.id === "string" ? idObj.id : null;
            if (!wid || !ot) continue;
            const isAvail = ot.status === "AVAILABLE";
            const latestStatus =
              typeof ot.latest_result_status === "string"
                ? ot.latest_result_status
                : typeof ot.latest_task_status === "string"
                  ? ot.latest_task_status
                  : isAvail
                    ? "idle"
                    : "unavailable";
            runtimeById.set(wid, {
              status: isAvail ? latestStatus : "unavailable",
              taskCount: typeof ot.task_count === "number" ? ot.task_count : 0,
              lastHeartbeatAt: typeof ot.latest_event_at === "string" ? ot.latest_event_at : null,
              skills: Array.isArray(ot.latest_skills_used)
                ? ot.latest_skills_used.filter((s): s is string => typeof s === "string")
                : [],
            });
          }
          provenance = body.telemetry_status === "AVAILABLE" ? "live" : "unavailable";
          reason = provenance === "live" ? undefined : String(body.supervisor_status ?? "telemetry_unavailable");
        } else {
          provenance = "unavailable";
          reason = "simulated_telemetry_rejected";
        }
      } else {
        reason = `backend_http_${res.status}`;
      }
    } catch {
      reason = "backend_unreachable";
    }
  }

  const nodes: AgentMapNode[] = templates.map((w, idx) => {
    const rt = runtimeById.get(w.id);
    return {
      id: w.id,
      numericId: idx + 1,
      name: w.name,
      department: w.department,
      focus: w.department,
      specialty: w.specialty,
      status: rt?.status ?? "unavailable",
      taskCount: rt?.taskCount ?? 0,
      lastHeartbeatAt: rt?.lastHeartbeatAt ?? null,
      skills: rt?.skills ?? [],
    };
  });

  const rosterCheck = validateAgentRoster(nodes);
  const payload: AgentMapResponse = {
    provenance,
    retrievedAt,
    rosterCount: nodes.length,
    completeRoster: rosterCheck.valid,
    reason: rosterCheck.valid ? reason : "incomplete_roster",
    researchOnly: true,
    brokerExecution: false,
    nodes,
    edges: [], // No invented agent-to-agent control links
  };

  return Response.json(payload, {
    status: 200,
    headers: { "Cache-Control": "no-store" },
  });
}
