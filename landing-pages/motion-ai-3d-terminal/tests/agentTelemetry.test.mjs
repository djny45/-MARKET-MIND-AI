import test from "node:test";
import assert from "node:assert/strict";

import { fetchAgentTelemetry } from "../src/lib/agentTelemetry.ts";

test("fails closed UNAVAILABLE when MARKET_MIND_API_URL is unset", async () => {
  const result = await fetchAgentTelemetry({}, async () => {
    throw new Error("fetch must not be called when backend is unconfigured");
  });
  assert.equal(result.telemetryStatus, "UNAVAILABLE");
  assert.equal(result.demoMode, false);
  assert.equal(result.researchOnly, true);
  assert.equal(result.brokerExecution, false);
  assert.equal(result.supervisorHeartbeat, null);
  assert.equal(result.reason, "backend_unconfigured");
});

test("sends server bearer token upstream, parses live Ollama telemetry, and never leaks token", async () => {
  const calls = [];
  const mockFetch = async (url, init) => {
    calls.push({ url: String(url), init });
    return Response.json({
      telemetry_status: "AVAILABLE",
      supervisor_status: "healthy",
      data_origin: "persisted_sqlite_runtime",
      demo_mode: false,
      supervisor_heartbeat: {
        instance_id: "pid-999",
        process_id: 999,
        state: "running",
        health: "healthy",
        is_live: true,
        heartbeat_at: "2026-12-29T14:00:00+00:00",
        heartbeat_age_seconds: 0.5,
        stale_after_seconds: 15.0,
        poll_interval_seconds: 2.0,
        max_concurrency: 4,
        last_error_type: null,
      },
      reconciliation: {
        roster_count: 550,
        persisted_task_agents: 2,
      },
      provenance: {
        latest_event_at: "2026-12-29T14:00:00+00:00",
      },
      agents: [
        {
          roster_identity: { id: "worker_001" },
          operational_telemetry: {
            status: "AVAILABLE",
            task_count: 1,
            latest_task_id: "task-1",
            latest_task_status: "completed",
            latest_result_status: "completed_with_llm",
            latest_result_mode: "shared_core_synthesis",
            llm_result_available: true,
            llm_provider: "ollama_local",
            llm_model: "qwen2.5:1.5b",
            latest_summary_excerpt: "## Findings\nSupplied data reviewed.",
            latest_event_at: "2026-12-29T14:00:00+00:00",
          },
        },
        {
          roster_identity: { id: "worker_002" },
          operational_telemetry: {
            status: "AVAILABLE",
            task_count: 1,
            latest_task_id: "task-2",
            latest_task_status: "completed",
            latest_result_status: "provider_not_configured",
            latest_result_mode: "provider_unavailable_or_not_configured",
            llm_result_available: false,
            llm_provider: null,
            llm_model: null,
            latest_summary_excerpt: null,
            latest_event_at: "2026-12-29T13:59:00+00:00",
          },
        },
      ],
    });
  };

  const result = await fetchAgentTelemetry(
    {
      MARKET_MIND_API_URL: "https://backend.test",
      MARKET_MIND_API_TOKEN: "super-secret-bearer-token-value",
    },
    mockFetch,
    { limit: 10 },
  );

  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "https://backend.test/api/workers/telemetry?limit=10");
  assert.equal(calls[0].init.headers.Authorization, "Bearer super-secret-bearer-token-value");
  assert.ok(!JSON.stringify(result).includes("super-secret-bearer-token-value"));

  assert.equal(result.telemetryStatus, "AVAILABLE");
  assert.equal(result.supervisorStatus, "healthy");
  assert.equal(result.supervisorHeartbeat?.isLive, true);
  assert.equal(result.persistedTaskAgents, 2);
  assert.equal(result.agents[0].latestResultStatus, "completed_with_llm");
  assert.equal(result.agents[0].llmResultAvailable, true);
  assert.equal(result.agents[0].llmModel, "qwen2.5:1.5b");
  assert.equal(result.agents[1].latestResultStatus, "provider_not_configured");
  assert.equal(result.agents[1].llmResultAvailable, false);
});

test("rejects simulated demo telemetry and fails closed UNAVAILABLE", async () => {
  const result = await fetchAgentTelemetry(
    { MARKET_MIND_API_URL: "https://backend.test" },
    async () => Response.json({
      telemetry_status: "DEMO_SIMULATED",
      demo_mode: true,
      agents: [],
    }),
  );
  assert.equal(result.telemetryStatus, "UNAVAILABLE");
  assert.equal(result.reason, "simulated_telemetry_rejected");
});

test("propagates STALE supervisor status honestly", async () => {
  const result = await fetchAgentTelemetry(
    { MARKET_MIND_API_URL: "https://backend.test" },
    async () => Response.json({
      telemetry_status: "STALE",
      supervisor_status: "stale",
      data_origin: "persisted_sqlite_runtime",
      demo_mode: false,
      supervisor_heartbeat: {
        instance_id: "pid-10",
        process_id: 10,
        state: "running",
        health: "stale",
        is_live: false,
        heartbeat_at: "2026-12-29T10:00:00+00:00",
        heartbeat_age_seconds: 1200,
        stale_after_seconds: 15,
      },
      reconciliation: { roster_count: 550, persisted_task_agents: 0 },
      agents: [],
    }),
  );
  assert.equal(result.telemetryStatus, "STALE");
  assert.equal(result.supervisorStatus, "stale");
  assert.equal(result.supervisorHeartbeat?.isLive, false);
});

test("telemetry route exports GET only (read-only boundary)", async () => {
  const route = await import("../src/app/api/agents/telemetry/route.ts");
  assert.equal(typeof route.GET, "function");
  for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
    assert.equal(route[method], undefined, `${method} must not be exported`);
  }
});
