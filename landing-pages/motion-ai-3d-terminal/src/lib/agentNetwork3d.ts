/**
 * Original, license-safe 3D 550-agent finance network geometry, roster validation,
 * filtering, and perspective projection (Issue #144).
 *
 * Strictly separates static roster identities (worker_001..worker_550) from
 * runtime telemetry provenance ("live" | "database-simulated" | "unavailable").
 * Never invents agent-to-agent control links; only explicit backend-defined
 * edges are rendered. Research-only; no brokerage execution.
 */

export const EXPECTED_AGENT_COUNT = 550;

export type AgentProvenance = "live" | "database-simulated" | "unavailable";

export type AgentMapNode = {
  id: string; // stable worker_001..worker_550
  numericId: number;
  name: string;
  department: string;
  focus: string;
  specialty: string;
  status: string;
  taskCount: number;
  lastHeartbeatAt: string | null;
  skills: string[];
};

export type AgentMapEdge = {
  source: string;
  target: string;
  relation: string;
};

export type AgentMapResponse = {
  provenance: AgentProvenance;
  retrievedAt: string;
  rosterCount: number;
  completeRoster: boolean;
  reason?: string;
  researchOnly: true;
  brokerExecution: false;
  nodes: AgentMapNode[];
  edges: AgentMapEdge[];
};

export type PositionedAgentNode = AgentMapNode & {
  x: number;
  y: number;
  z: number;
  ring: number;
};

export type ProjectedNode = {
  node: PositionedAgentNode;
  sx: number;
  sy: number;
  depth: number;
  radius: number;
};

export type RosterValidationResult = {
  valid: boolean;
  expectedCount: number;
  actualCount: number;
  duplicateIds: string[];
  invalidIds: string[];
  missingIds: string[];
};

const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));
const WORKER_ID_RE = /^worker_(\d{3})$/;

export function validateAgentRoster(nodes: readonly AgentMapNode[]): RosterValidationResult {
  const seen = new Set<string>();
  const duplicateIds: string[] = [];
  const invalidIds: string[] = [];

  for (const node of nodes) {
    const id = typeof node?.id === "string" ? node.id : "";
    if (!WORKER_ID_RE.test(id)) {
      invalidIds.push(id || "<empty>");
      continue;
    }
    if (seen.has(id)) {
      duplicateIds.push(id);
    } else {
      seen.add(id);
    }
  }

  const missingIds: string[] = [];
  for (let i = 1; i <= EXPECTED_AGENT_COUNT; i++) {
    const expected = `worker_${String(i).padStart(3, "0")}`;
    if (!seen.has(expected)) missingIds.push(expected);
  }

  return {
    valid:
      nodes.length === EXPECTED_AGENT_COUNT &&
      duplicateIds.length === 0 &&
      invalidIds.length === 0 &&
      missingIds.length === 0,
    expectedCount: EXPECTED_AGENT_COUNT,
    actualCount: nodes.length,
    duplicateIds,
    invalidIds,
    missingIds,
  };
}

/**
 * Deterministic 3D Fibonacci-sphere + concentric desk shell layout.
 * Maps each stable agent ID to the exact same 3D point across renders and refreshes.
 */
export function build3DNetworkLayout(
  nodes: readonly AgentMapNode[],
  edges: readonly AgentMapEdge[] = [],
): { nodes: PositionedAgentNode[]; edges: AgentMapEdge[] } {
  const sorted = [...nodes].sort((a, b) => a.id.localeCompare(b.id));
  const total = Math.max(1, sorted.length);
  const validIds = new Set(sorted.map((n) => n.id));

  const departments = Array.from(new Set(sorted.map((n) => n.department))).sort();
  const deptIndex = new Map(departments.map((d, i) => [d, i]));

  const positioned: PositionedAgentNode[] = sorted.map((node, index) => {
    const t = (index + 0.5) / total;
    const yUnit = 1 - 2 * t;
    const radial = Math.sqrt(Math.max(0, 1 - yUnit * yUnit));
    const theta = GOLDEN_ANGLE * index;
    const dIdx = deptIndex.get(node.department) ?? 0;
    const ring = dIdx % 3;
    const shellRadius = 0.78 + ring * 0.14;

    return {
      ...node,
      x: Number((Math.cos(theta) * radial * shellRadius).toFixed(6)),
      y: Number((yUnit * shellRadius).toFixed(6)),
      z: Number((Math.sin(theta) * radial * shellRadius).toFixed(6)),
      ring,
    };
  });

  // Never invent edges; keep only explicit backend-defined edges whose endpoints exist.
  const verifiedEdges = edges.filter(
    (e) =>
      typeof e.source === "string" &&
      typeof e.target === "string" &&
      e.source !== e.target &&
      validIds.has(e.source) &&
      validIds.has(e.target),
  );

  return { nodes: positioned, edges: verifiedEdges };
}

export function filterNetworkNodes<T extends AgentMapNode>(
  nodes: readonly T[],
  filter: { focus?: string; status?: string; query?: string },
): T[] {
  const focus = (filter.focus ?? "all").trim().toLowerCase();
  const status = (filter.status ?? "all").trim().toLowerCase();
  const query = (filter.query ?? "").trim().toLowerCase();

  return nodes.filter((node) => {
    if (focus !== "all" && node.focus.toLowerCase() !== focus && node.department.toLowerCase() !== focus) {
      return false;
    }
    if (status !== "all" && node.status.toLowerCase() !== status) {
      return false;
    }
    if (query) {
      const hay = `${node.id} ${node.name} ${node.department} ${node.focus} ${node.specialty}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });
}

export function projectNodes3D(
  nodes: readonly PositionedAgentNode[],
  camera: { yaw: number; pitch: number; zoom: number },
  viewport: { width: number; height: number },
): ProjectedNode[] {
  const cosY = Math.cos(camera.yaw);
  const sinY = Math.sin(camera.yaw);
  const cosP = Math.cos(camera.pitch);
  const sinP = Math.sin(camera.pitch);
  const cx = viewport.width / 2;
  const cy = viewport.height / 2;
  const scale = Math.min(viewport.width, viewport.height) * 0.42 * camera.zoom;
  const camDist = 3.2;

  const projected: ProjectedNode[] = nodes.map((node) => {
    // Rotate around Y (yaw)
    const x1 = node.x * cosY - node.z * sinY;
    const z1 = node.x * sinY + node.z * cosY;
    // Rotate around X (pitch)
    const y2 = node.y * cosP - z1 * sinP;
    const z2 = node.y * sinP + z1 * cosP;

    const perspective = camDist / Math.max(0.6, camDist - z2);
    const sx = cx + x1 * scale * perspective;
    const sy = cy - y2 * scale * perspective;
    const radius = Math.max(1.8, Math.min(5.2, 2.2 * perspective * Math.sqrt(camera.zoom)));
    return { node, sx, sy, depth: z2, radius };
  });

  // Painter's algorithm: back-to-front
  projected.sort((a, b) => a.depth - b.depth);
  return projected;
}

export function pickNodeAtPoint(
  projected: readonly ProjectedNode[],
  px: number,
  py: number,
  hitPadding = 5,
): PositionedAgentNode | null {
  // Iterate front-to-back so closest node wins
  for (let i = projected.length - 1; i >= 0; i--) {
    const item = projected[i];
    const dx = px - item.sx;
    const dy = py - item.sy;
    const hitR = item.radius + hitPadding;
    if (dx * dx + dy * dy <= hitR * hitR) {
      return item.node;
    }
  }
  return null;
}

export function parseAgentMapPayload(raw: unknown): AgentMapResponse {
  const now = new Date().toISOString();
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return {
      provenance: "unavailable",
      retrievedAt: now,
      rosterCount: 0,
      completeRoster: false,
      reason: "invalid_agent_map_payload",
      researchOnly: true,
      brokerExecution: false,
      nodes: [],
      edges: [],
    };
  }
  const obj = raw as Record<string, unknown>;
  const provRaw = obj.provenance;
  const provenance: AgentProvenance =
    provRaw === "live" || provRaw === "database-simulated" || provRaw === "unavailable"
      ? provRaw
      : "unavailable";
  const nodes = Array.isArray(obj.nodes) ? (obj.nodes as AgentMapNode[]) : [];
  const edges = Array.isArray(obj.edges) ? (obj.edges as AgentMapEdge[]) : [];
  const check = validateAgentRoster(nodes);
  return {
    provenance,
    retrievedAt: typeof obj.retrievedAt === "string" ? obj.retrievedAt : now,
    rosterCount: nodes.length,
    completeRoster: check.valid,
    reason: typeof obj.reason === "string" ? obj.reason : check.valid ? undefined : "incomplete_or_invalid_roster",
    researchOnly: true,
    brokerExecution: false,
    nodes,
    edges,
  };
}
