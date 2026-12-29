/**
 * Strict 1:1 binding of 550 visible 3D field points to persistent agent IDs
 * (worker_001..worker_550) and backend lifecycle states (Issue #142).
 *
 * Never fabricates activity or labels simulated/offline states as live.
 */

export const FIELD_AGENT_COUNT = 550;

export type AgentFieldState =
  | "idle"
  | "researching"
  | "analyzing"
  | "collaborating"
  | "updating"
  | "awaiting_approval"
  | "paused"
  | "failed_offline";

export type BoundAgentPoint = {
  agentId: string;
  numericId: number;
  name: string;
  role: string;
  department: string;
  state: AgentFieldState;
  currentTask: string | null;
  skills: string[];
  taskCount: number;
  lastHeartbeat: string | null;
  lastUpdate: string | null;
  activeVersion: number | null;
  isStale: boolean;
  x: number;
  y: number;
  z: number;
};

export type GlobalFieldOverlay = {
  totalPoints: number;
  reconciled: boolean;
  activeCount: number;
  taskThroughputTotal: number;
  staleCount: number;
  failedCount: number;
  domainCounts: Record<string, number>;
  stateCounts: Record<AgentFieldState, number>;
  provenance: "live" | "stale" | "unavailable";
  retrievedAt: string;
  duplicateIds: string[];
  missingIds: string[];
};

const VALID_STATES = new Set<AgentFieldState>([
  "idle",
  "researching",
  "analyzing",
  "collaborating",
  "updating",
  "awaiting_approval",
  "paused",
  "failed_offline",
]);

const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));
const WORKER_RE = /^worker_(\d{3})$/;

export function normalizeFieldState(raw: unknown): AgentFieldState {
  if (typeof raw === "string") {
    const clean = raw.trim().toLowerCase();
    if (VALID_STATES.has(clean as AgentFieldState)) return clean as AgentFieldState;
    if (clean === "completed_with_llm" || clean === "completed") return "idle";
    if (clean === "running") return "researching";
    if (clean === "queued") return "analyzing";
    if (clean === "failed" || clean === "unavailable") return "failed_offline";
  }
  return "failed_offline";
}

export function bind550AgentField(
  records: readonly {
    agent_id: string;
    name?: string;
    role?: string;
    department?: string;
    state?: string;
    current_task?: string | null;
    skills?: string[];
    task_count?: number;
    last_heartbeat?: string | null;
    last_update?: string | null;
    active_version?: number | null;
    is_stale?: boolean;
  }[],
  retrievedAt = new Date().toISOString(),
): { points: BoundAgentPoint[]; overlay: GlobalFieldOverlay } {
  const seen = new Set<string>();
  const duplicateIds: string[] = [];
  const validRecords: typeof records[number][] = [];

  for (const r of records) {
    const id = typeof r?.agent_id === "string" ? r.agent_id : "";
    if (!WORKER_RE.test(id)) continue;
    if (seen.has(id)) {
      duplicateIds.push(id);
      continue;
    }
    seen.add(id);
    validRecords.push(r);
  }

  const missingIds: string[] = [];
  for (let i = 1; i <= FIELD_AGENT_COUNT; i++) {
    const id = `worker_${String(i).padStart(3, "0")}`;
    if (!seen.has(id)) missingIds.push(id);
  }

  validRecords.sort((a, b) => a.agent_id.localeCompare(b.agent_id));

  const stateCounts: Record<AgentFieldState, number> = {
    idle: 0,
    researching: 0,
    analyzing: 0,
    collaborating: 0,
    updating: 0,
    awaiting_approval: 0,
    paused: 0,
    failed_offline: 0,
  };
  const domainCounts: Record<string, number> = {};
  let taskThroughputTotal = 0;
  let staleCount = 0;

  const total = Math.max(1, validRecords.length);
  const points: BoundAgentPoint[] = validRecords.map((rec, idx) => {
    const m = WORKER_RE.exec(rec.agent_id);
    const numericId = m ? Number(m[1]) : idx + 1;
    const state = normalizeFieldState(rec.state);
    stateCounts[state] += 1;
    const dept = rec.department ?? "General";
    domainCounts[dept] = (domainCounts[dept] ?? 0) + 1;
    const tasks = typeof rec.task_count === "number" && Number.isFinite(rec.task_count) ? rec.task_count : 0;
    taskThroughputTotal += tasks;
    const isStale = rec.is_stale === true;
    if (isStale) staleCount += 1;

    const t = (idx + 0.5) / total;
    const yUnit = 1 - 2 * t;
    const radial = Math.sqrt(Math.max(0, 1 - yUnit * yUnit));
    const theta = GOLDEN_ANGLE * idx;

    return {
      agentId: rec.agent_id,
      numericId,
      name: rec.name ?? rec.agent_id,
      role: rec.role ?? "Analytical Researcher",
      department: dept,
      state,
      currentTask: rec.current_task ?? null,
      skills: Array.isArray(rec.skills) ? rec.skills : [],
      taskCount: tasks,
      lastHeartbeat: rec.last_heartbeat ?? null,
      lastUpdate: rec.last_update ?? null,
      activeVersion: typeof rec.active_version === "number" ? rec.active_version : null,
      isStale,
      x: Number((Math.cos(theta) * radial).toFixed(6)),
      y: Number(yUnit.toFixed(6)),
      z: Number((Math.sin(theta) * radial).toFixed(6)),
    };
  });

  const activeCount =
    stateCounts.idle +
    stateCounts.researching +
    stateCounts.analyzing +
    stateCounts.collaborating +
    stateCounts.updating +
    stateCounts.awaiting_approval;

  const provenance: GlobalFieldOverlay["provenance"] =
    activeCount === 0 ? "unavailable" : staleCount > 0 ? "stale" : "live";

  return {
    points,
    overlay: {
      totalPoints: points.length,
      reconciled: points.length === FIELD_AGENT_COUNT && duplicateIds.length === 0 && missingIds.length === 0,
      activeCount,
      taskThroughputTotal,
      staleCount,
      failedCount: stateCounts.failed_offline,
      domainCounts,
      stateCounts,
      provenance,
      retrievedAt,
      duplicateIds,
      missingIds,
    },
  };
}
