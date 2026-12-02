import { asc } from "drizzle-orm";
import { db } from "@/db";
import { agents } from "@/db/schema";
import { ensureSeeded } from "@/lib/engine";

const EXPECTED_AGENT_COUNT = 550;

export type AgentMapRecord = {
  id: number;
  codename: string;
  role: string;
  focus: string;
  specialty: string;
  status: string;
};

export type AgentMapSnapshot = {
  dataOrigin: "database-simulated";
  asOf: string;
  expectedAgentCount: number;
  returnedAgentCount: number;
  complete: boolean;
  statusCounts: Record<string, number>;
  agents: AgentMapRecord[];
};

/**
 * Read the complete, stable-ID agent roster for the 3D field.
 *
 * The terminal database currently stores generated/simulated agent telemetry.
 * This endpoint deliberately labels that provenance and does not invent
 * heartbeat, task, or autonomous-learning state that is not persisted.
 */
export async function getAgentMapSnapshot(): Promise<AgentMapSnapshot> {
  await ensureSeeded();

  const rows = await db
    .select({
      id: agents.id,
      codename: agents.codename,
      role: agents.role,
      focus: agents.focus,
      specialty: agents.specialty,
      status: agents.status,
    })
    .from(agents)
    .orderBy(asc(agents.id))
    .limit(EXPECTED_AGENT_COUNT);

  const statusCounts: Record<string, number> = {};
  for (const row of rows) {
    statusCounts[row.status] = (statusCounts[row.status] ?? 0) + 1;
  }

  return {
    dataOrigin: "database-simulated",
    asOf: new Date().toISOString(),
    expectedAgentCount: EXPECTED_AGENT_COUNT,
    returnedAgentCount: rows.length,
    complete: rows.length === EXPECTED_AGENT_COUNT,
    statusCounts,
    agents: rows,
  };
}
