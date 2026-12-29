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
