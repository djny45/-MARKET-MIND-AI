/**
 * Authenticated, fail-closed server bridge to MARKET-MIND-AI backend
 * operational agent telemetry (/api/workers/telemetry).
 *
 * Strictly separates static roster profiles from persisted runtime telemetry.
 * Rejects demo/simulated telemetry and fails closed to UNAVAILABLE whenever
 * the backend is unconfigured, unreachable, unauthorized, or unhealthy.
 */

export type TelemetryStatus = "AVAILABLE" | "STALE" | "UNAVAILABLE";

export type SupervisorHeartbeatView = {
  instanceId: string;
  processId: number | null;
  state: string;
  health: string;
  isLive: boolean;
  heartbeatAt: string | null;
  heartbeatAgeSeconds: number | null;
  staleAfterSeconds: number | null;
  pollIntervalSeconds: number | null;
  maxConcurrency: number | null;
  lastErrorType: string | null;
};

export type AgentRuntimeTelemetryView = {
  workerId: string;
  status: "AVAILABLE" | "UNAVAILABLE";
  taskCount: number;
  latestTaskId: string | null;
  latestTaskStatus: string | null;
  latestResultStatus: string | null;
  latestResultMode: string | null;
  llmResultAvailable: boolean;
  llmProvider: string | null;
  llmModel: string | null;
  latestSummaryExcerpt: string | null;
  latestAuditStatus: "passed" | "failed" | "not_audited";
  latestAuditFailedChecks: string[];
  latestSkillsUsed: string[];
  latestEventAt: string | null;
};

export type AgentTelemetrySnapshot = {
  telemetryStatus: TelemetryStatus;
  supervisorStatus: string;
  dataOrigin: "persisted_sqlite_runtime" | "unavailable";
  demoMode: false;
  researchOnly: true;
  brokerExecution: false;
  supervisorHeartbeat: SupervisorHeartbeatView | null;
  persistedTaskAgents: number;
  rosterCount: number;
  agents: AgentRuntimeTelemetryView[];
  checkedAt: string;
  latestEventAt: string | null;
  reason?: string;
};

export function unavailableTelemetry(reason: string): AgentTelemetrySnapshot {
  return {
    telemetryStatus: "UNAVAILABLE",
    supervisorStatus: "not_started",
    dataOrigin: "unavailable",
    demoMode: false,
    researchOnly: true,
    brokerExecution: false,
    supervisorHeartbeat: null,
    persistedTaskAgents: 0,
    rosterCount: 550,
    agents: [],
    checkedAt: new Date().toISOString(),
    latestEventAt: null,
    reason,
  };
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function asString(value: unknown): string | null {
  return typeof value === "string" && value.trim().length > 0 ? value : null;
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function parseHeartbeat(raw: unknown): SupervisorHeartbeatView | null {
  const hb = asRecord(raw);
  if (!hb) return null;
  const instanceId = asString(hb.instance_id);
  const state = asString(hb.state);
  if (!instanceId || !state) return null;
  const health = asString(hb.health) ?? "unknown";
  return {
    instanceId,
    processId: asNumber(hb.process_id),
    state,
    health,
    isLive: hb.is_live === true,
    heartbeatAt: asString(hb.heartbeat_at),
    heartbeatAgeSeconds: asNumber(hb.heartbeat_age_seconds),
    staleAfterSeconds: asNumber(hb.stale_after_seconds),
    pollIntervalSeconds: asNumber(hb.poll_interval_seconds),
    maxConcurrency: asNumber(hb.max_concurrency),
    lastErrorType: asString(hb.last_error_type),
  };
}

function parseAgentEntry(raw: unknown): AgentRuntimeTelemetryView | null {
  const row = asRecord(raw);
  if (!row) return null;
  const identity = asRecord(row.roster_identity);
  const tel = asRecord(row.operational_telemetry);
  if (!identity || !tel) return null;
  const workerId = asString(identity.id);
  if (!workerId) return null;
  const status = tel.status === "AVAILABLE" ? "AVAILABLE" : "UNAVAILABLE";
  return {
    workerId,
    status,
    taskCount: asNumber(tel.task_count) ?? 0,
    latestTaskId: asString(tel.latest_task_id),
    latestTaskStatus: asString(tel.latest_task_status),
    latestResultStatus: asString(tel.latest_result_status),
    latestResultMode: asString(tel.latest_result_mode),
    llmResultAvailable: tel.llm_result_available === true,
    llmProvider: asString(tel.llm_provider),
    llmModel: asString(tel.llm_model),
    latestSummaryExcerpt: asString(tel.latest_summary_excerpt),
    latestAuditStatus:
      tel.latest_audit_status === "passed"
        ? "passed"
        : tel.latest_audit_status === "failed"
          ? "failed"
          : "not_audited",
    latestAuditFailedChecks: Array.isArray(tel.latest_audit_failed_checks)
      ? tel.latest_audit_failed_checks.filter((x): x is string => typeof x === "string").slice(0, 10)
      : [],
    latestSkillsUsed: Array.isArray(tel.latest_skills_used)
      ? tel.latest_skills_used.filter((x): x is string => typeof x === "string").slice(0, 5)
      : [],
    latestEventAt: asString(tel.latest_event_at),
  };
}

export async function fetchAgentTelemetry(
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
  options?: { workerId?: string | null; limit?: number; department?: string | null; signal?: AbortSignal },
): Promise<AgentTelemetrySnapshot> {
  const base = env.MARKET_MIND_API_URL?.replace(/\/$/, "") ?? "";
  if (!base) return unavailableTelemetry("backend_unconfigured");

  const timeoutRaw = Number(env.MARKET_MIND_API_TIMEOUT_MS ?? 5000);
  const timeoutMs = Number.isFinite(timeoutRaw) && timeoutRaw > 0 ? timeoutRaw : 5000;

  let upstreamUrl: string;
  if (options?.workerId) {
    if (!/^worker_\d{3}$/.test(options.workerId)) {
      return unavailableTelemetry("invalid_worker_id");
    }
    upstreamUrl = `${base}/api/workers/${encodeURIComponent(options.workerId)}/telemetry`;
  } else {
    const query = new URLSearchParams();
    const limit = options?.limit ?? 550;
    const bounded = Math.max(1, Math.min(550, Math.floor(limit)));
    query.set("limit", String(bounded));
    if (options?.department && /^[a-z0-9_]+$/.test(options.department)) {
      query.set("department", options.department);
    }
    upstreamUrl = `${base}/api/workers/telemetry?${query.toString()}`;
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const forward = () => controller.abort();
  options?.signal?.addEventListener("abort", forward, { once: true });

  try {
    const headers: Record<string, string> = { Accept: "application/json" };
    const token = env.MARKET_MIND_API_TOKEN?.trim();
    if (token) headers.Authorization = `Bearer ${token}`;
    const vercelBypass = env.MARKET_MIND_VERCEL_BYPASS?.trim();
    if (vercelBypass) headers["x-vercel-protection-bypass"] = vercelBypass;

    const response = await fetchImpl(upstreamUrl, {
      headers,
      cache: "no-store",
      redirect: "error",
      signal: controller.signal,
    });
    if (response.status === 401 || response.status === 403) {
      return unavailableTelemetry("authentication_required");
    }
    if (!response.ok) {
      return unavailableTelemetry(`backend_http_${response.status}`);
    }

    const payload = asRecord(await response.json().catch(() => null));
    if (!payload) return unavailableTelemetry("invalid_backend_payload");
    if (payload.demo_mode === true || payload.telemetry_status === "DEMO_SIMULATED") {
      return unavailableTelemetry("simulated_telemetry_rejected");
    }

    // Single-worker route returns roster_identity + operational_telemetry at top level
    if (options?.workerId) {
      const single = parseAgentEntry(payload);
      if (!single) return unavailableTelemetry("invalid_worker_payload");
      const provenance = asRecord(payload.provenance);
      return {
        telemetryStatus: single.status === "AVAILABLE" ? "AVAILABLE" : "UNAVAILABLE",
        supervisorStatus: "single_worker_lookup",
        dataOrigin: single.status === "AVAILABLE" ? "persisted_sqlite_runtime" : "unavailable",
        demoMode: false,
        researchOnly: true,
        brokerExecution: false,
        supervisorHeartbeat: null,
        persistedTaskAgents: single.status === "AVAILABLE" ? 1 : 0,
        rosterCount: 550,
        agents: [single],
        checkedAt: new Date().toISOString(),
        latestEventAt: asString(provenance?.latest_event_at) ?? single.latestEventAt,
      };
    }

    const rawStatus = asString(payload.telemetry_status);
    const telemetryStatus: TelemetryStatus =
      rawStatus === "AVAILABLE" ? "AVAILABLE"
      : rawStatus === "STALE" ? "STALE"
      : "UNAVAILABLE";

    const heartbeat = parseHeartbeat(payload.supervisor_heartbeat);
    const reconciliation = asRecord(payload.reconciliation);
    const provenance = asRecord(payload.provenance);
    const rawAgents = Array.isArray(payload.agents) ? payload.agents : [];
    const agents = rawAgents
      .map(parseAgentEntry)
      .filter((entry): entry is AgentRuntimeTelemetryView => entry !== null);

    return {
      telemetryStatus,
      supervisorStatus: asString(payload.supervisor_status) ?? heartbeat?.health ?? "not_started",
      dataOrigin:
        payload.data_origin === "persisted_sqlite_runtime"
          ? "persisted_sqlite_runtime"
          : "unavailable",
      demoMode: false,
      researchOnly: true,
      brokerExecution: false,
      supervisorHeartbeat: heartbeat,
      persistedTaskAgents: asNumber(reconciliation?.persisted_task_agents) ?? agents.filter((a) => a.status === "AVAILABLE").length,
      rosterCount: asNumber(reconciliation?.roster_count) ?? 550,
      agents,
      checkedAt: new Date().toISOString(),
      latestEventAt: asString(provenance?.latest_event_at),
    };
  } catch {
    return unavailableTelemetry("backend_unreachable");
  } finally {
    clearTimeout(timer);
    options?.signal?.removeEventListener("abort", forward);
  }
}


export type AgentSelfModelView = {
  available: boolean;
  reason?: string;
  agentId: string;
  health: string;
  totalTasks: number;
  completedTasks: number;
  failedTasks: number;
  llmResultsCount: number;
  nonLlmResultsCount: number;
  auditPassRate: number | null;
  latestAuditStatus: string;
  calibrationScore: number | null;
  departmentCalibrationScore: number | null;
  scoredClaims: number;
  pendingClaims: number;
  unscorableClaims: number;
  latestInputFreshness: string | null;
  latestSkillsUsed: string[];
  pendingProposalsCount: number;
  approvedLessonsCount: number;
  uncertaintyStatement: string | null;
  missingEvidence: string[];
};

export type AgentProposalView = {
  proposalId: string;
  workerId: string;
  title: string;
  lessonSummary: string;
  proposedAdjustment: string;
  status: string;
  createdAt: string;
  reviewer: string | null;
  reviewNote: string | null;
};

function buildBackendHeaders(env: Record<string, string | undefined>, jsonBody = false): Record<string, string> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (jsonBody) headers["Content-Type"] = "application/json";
  const token = env.MARKET_MIND_API_TOKEN?.trim();
  if (token) headers.Authorization = `Bearer ${token}`;
  const vercelBypass = env.MARKET_MIND_VERCEL_BYPASS?.trim();
  if (vercelBypass) headers["x-vercel-protection-bypass"] = vercelBypass;
  return headers;
}

export async function fetchAgentSelfModel(
  workerId: string,
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
  signal?: AbortSignal,
): Promise<AgentSelfModelView> {
  const unavailable = (reason: string): AgentSelfModelView => ({
    available: false,
    reason,
    agentId: workerId,
    health: "unavailable",
    totalTasks: 0,
    completedTasks: 0,
    failedTasks: 0,
    llmResultsCount: 0,
    nonLlmResultsCount: 0,
    auditPassRate: null,
    latestAuditStatus: "not_audited",
    calibrationScore: null,
    departmentCalibrationScore: null,
    scoredClaims: 0,
    pendingClaims: 0,
    unscorableClaims: 0,
    latestInputFreshness: null,
    latestSkillsUsed: [],
    pendingProposalsCount: 0,
    approvedLessonsCount: 0,
    uncertaintyStatement: null,
    missingEvidence: [],
  });

  if (!/^worker_\d{3}$/.test(workerId)) return unavailable("invalid_worker_id");
  const base = env.MARKET_MIND_API_URL?.replace(/\/$/, "") ?? "";
  if (!base) return unavailable("backend_unconfigured");

  try {
    const res = await fetchImpl(`${base}/api/analytical-agents/${encodeURIComponent(workerId)}/self`, {
      headers: buildBackendHeaders(env),
      cache: "no-store",
      redirect: "error",
      signal,
    });
    if (!res.ok) return unavailable(`backend_http_${res.status}`);
    const body = asRecord(await res.json().catch(() => null));
    if (!body) return unavailable("invalid_backend_payload");

    const stats = asRecord(body.task_stats) ?? {};
    const audit = asRecord(body.audit_summary) ?? {};
    const track = asRecord(body.track_record) ?? {};
    const fresh = asRecord(body.data_freshness) ?? {};
    const skills = asRecord(body.skills) ?? {};
    const gov = asRecord(body.governance) ?? {};

    return {
      available: true,
      agentId: asString(body.agent_id) ?? workerId,
      health: asString(body.health) ?? "unknown",
      totalTasks: asNumber(stats.total_tasks) ?? 0,
      completedTasks: asNumber(stats.completed_tasks) ?? 0,
      failedTasks: asNumber(stats.failed_tasks) ?? 0,
      llmResultsCount: asNumber(stats.llm_results_count) ?? 0,
      nonLlmResultsCount: asNumber(stats.non_llm_results_count) ?? 0,
      auditPassRate: asNumber(audit.audit_pass_rate),
      latestAuditStatus: asString(audit.latest_audit_status) ?? "not_audited",
      calibrationScore: asNumber(track.calibration_score),
      departmentCalibrationScore: asNumber(track.department_calibration_score),
      scoredClaims: asNumber(track.scored_claims) ?? 0,
      pendingClaims: asNumber(track.pending_claims) ?? 0,
      unscorableClaims: asNumber(track.unscorable_claims) ?? 0,
      latestInputFreshness: asString(fresh.latest_input_freshness),
      latestSkillsUsed: Array.isArray(skills.latest_skills_used)
        ? skills.latest_skills_used.filter((x): x is string => typeof x === "string").slice(0, 5)
        : [],
      pendingProposalsCount: asNumber(gov.pending_proposals_count) ?? 0,
      approvedLessonsCount: asNumber(gov.approved_lessons_count) ?? 0,
      uncertaintyStatement: asString(body.uncertainty_statement),
      missingEvidence: Array.isArray(body.missing_evidence)
        ? body.missing_evidence.filter((x): x is string => typeof x === "string").slice(0, 10)
        : [],
    };
  } catch {
    return unavailable("backend_unreachable");
  }
}

export async function fetchAgentProposals(
  workerId: string,
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
  signal?: AbortSignal,
): Promise<{ available: boolean; proposals: AgentProposalView[]; reason?: string }> {
  if (!/^worker_\d{3}$/.test(workerId)) return { available: false, proposals: [], reason: "invalid_worker_id" };
  const base = env.MARKET_MIND_API_URL?.replace(/\/$/, "") ?? "";
  if (!base) return { available: false, proposals: [], reason: "backend_unconfigured" };

  try {
    const res = await fetchImpl(
      `${base}/api/analytical-agents/proposals?worker_id=${encodeURIComponent(workerId)}&limit=20`,
      { headers: buildBackendHeaders(env), cache: "no-store", redirect: "error", signal },
    );
    if (!res.ok) return { available: false, proposals: [], reason: `backend_http_${res.status}` };
    const body = asRecord(await res.json().catch(() => null));
    const list = Array.isArray(body?.proposals) ? body.proposals : [];
    const proposals: AgentProposalView[] = [];
    for (const raw of list) {
      const rec = asRecord(raw);
      if (!rec) continue;
      const proposalId = asString(rec.proposal_id);
      const title = asString(rec.title);
      if (!proposalId || !title) continue;
      proposals.push({
        proposalId,
        workerId: asString(rec.worker_id) ?? workerId,
        title,
        lessonSummary: asString(rec.lesson_summary) ?? "",
        proposedAdjustment: asString(rec.proposed_adjustment) ?? "",
        status: asString(rec.status) ?? "pending_review",
        createdAt: asString(rec.created_at) ?? "",
        reviewer: asString(rec.reviewer),
        reviewNote: asString(rec.review_note),
      });
    }
    return { available: true, proposals };
  } catch {
    return { available: false, proposals: [], reason: "backend_unreachable" };
  }
}

export async function reviewAgentProposal(
  proposalId: string,
  decision: "approved" | "rejected",
  reviewer: string,
  reviewNote = "",
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
): Promise<{ ok: boolean; status?: string; reason?: string }> {
  if (!/^[a-zA-Z0-9-]{8,80}$/.test(proposalId)) return { ok: false, reason: "invalid_proposal_id" };
  if (decision !== "approved" && decision !== "rejected") return { ok: false, reason: "invalid_decision" };
  const base = env.MARKET_MIND_API_URL?.replace(/\/$/, "") ?? "";
  if (!base) return { ok: false, reason: "backend_unconfigured" };

  try {
    const res = await fetchImpl(
      `${base}/api/analytical-agents/proposals/${encodeURIComponent(proposalId)}/review`,
      {
        method: "POST",
        headers: buildBackendHeaders(env, true),
        body: JSON.stringify({ decision, reviewer: reviewer.trim() || "terminal_operator", review_note: reviewNote }),
        cache: "no-store",
        redirect: "error",
      },
    );
    if (!res.ok) return { ok: false, reason: `backend_http_${res.status}` };
    const body = asRecord(await res.json().catch(() => null));
    return { ok: true, status: asString(body?.status) ?? decision };
  } catch {
    return { ok: false, reason: "backend_unreachable" };
  }
}
