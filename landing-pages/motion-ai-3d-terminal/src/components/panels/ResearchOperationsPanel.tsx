"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

type ProviderCapability = {
  name: string;
  market_group?: string;
  observations?: string[];
  access_mode?: string;
  documentation_url?: string | null;
  runtime_health?: string;
  runtime_freshness?: string;
  runtime_observations?: number;
  last_error?: string | null;
};

type Integration = {
  name: string;
  label: string;
  status: string;
  credential_configured: boolean;
  connection_verified: boolean;
  boundary: string;
};

type SkillMapping = {
  topic: string;
  available: boolean;
  skill_id?: string | null;
  skill_title?: string;
  agent_pool?: string;
  new_agents_created?: boolean;
  new_skills_created?: boolean;
};

type IntelligencePayload = {
  topics?: { topics?: string[]; mode?: string; agent_registry?: string } | null;
  skills?: SkillMapping[];
  providers?: {
    quality?: {
      providers?: ProviderCapability[];
      exchange_intelligence?: ProviderCapability[];
      summary?: {
        declared_capabilities?: number;
        runtime_observed_capabilities?: number;
        external_connections_verified?: number;
      };
      notes?: { tredye?: string; exocharts?: string };
    };
  } | null;
  integrations?: { integrations?: Integration[] } | null;
  failures?: Array<{ name: string; status: number }>;
};

function statusTone(status?: string): string {
  switch (status) {
    case "healthy":
    case "available":
      return "text-mint";
    case "degraded":
    case "not_observed":
      return "text-amber-200";
    case "unavailable":
      return "text-rose-300";
    default:
      return "text-muted";
  }
}

export function ResearchOperationsPanel() {
  const [data, setData] = useState<IntelligencePayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const response = await fetch("/api/research/intelligence", {
        cache: "no-store",
        signal,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(
          payload && typeof payload.detail === "string"
            ? payload.detail
            : `Research intelligence request failed (${response.status})`,
        );
      }
      setData(payload as IntelligencePayload);
    } catch (cause) {
      if (cause instanceof Error && cause.name === "AbortError") return;
      setData(null);
      setError(cause instanceof Error ? cause.message : "Research intelligence unavailable");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    queueMicrotask(() => { void load(controller.signal); });
    const timer = setInterval(() => { void load(); }, 60_000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [load]);

  const providers = useMemo(() => [
    ...(data?.providers?.quality?.providers ?? []),
    ...(data?.providers?.quality?.exchange_intelligence ?? []),
  ], [data]);
  const integrations = data?.integrations?.integrations ?? [];
  const skills = data?.skills ?? [];
  const summary = data?.providers?.quality?.summary;

  return (
    <section
      className="panel space-y-3 rounded-xl border border-iris/20 p-3 sm:p-4"
      aria-label="Research workflows and provider quality"
      style={{ transformStyle: "preserve-3d" }}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="font-mono text-[9px] tracking-[0.18em] text-iris uppercase">
            Unified intelligence · existing registry, skills and providers
          </div>
          <h2 className="mt-1 font-mono text-sm tracking-[0.12em] text-ink uppercase">
            Research workflows & provider quality
          </h2>
          <p className="mt-1 text-[10px] text-muted">
            Existing allowlisted skills and official public providers only. No new agent or execution layer.
          </p>
        </div>
        <button
          type="button"
          onClick={() => { void load(); }}
          className="rounded border border-line bg-carbon px-2 py-1 font-mono text-[9px] text-ink"
        >
          Refresh
        </button>
      </div>

      <div className="flex flex-wrap gap-x-4 gap-y-1 border-y border-line/50 py-2 font-mono text-[9px] text-muted">
        <span>Declared capabilities: {summary?.declared_capabilities ?? "—"}</span>
        <span>Runtime observed: {summary?.runtime_observed_capabilities ?? 0}</span>
        <span>External connections verified: {summary?.external_connections_verified ?? 0}</span>
        <span>Topics: {data?.topics?.topics?.length ?? 0}</span>
        {loading ? <span>refreshing…</span> : null}
      </div>

      {error ? (
        <div role="status" className="rounded-md border border-amber-400/30 bg-amber-400/[0.05] p-3 font-mono text-[10px] text-amber-100">
          {error}
        </div>
      ) : null}
      {data?.failures?.length ? (
        <div role="status" className="rounded-md border border-amber-400/30 bg-amber-400/[0.05] p-3 font-mono text-[10px] text-amber-100">
          Partial data: {data.failures.map((failure) => `${failure.name} HTTP ${failure.status}`).join(" · ")}
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Existing research workflows</h3>
          <div className="mt-2 max-h-64 space-y-2 overflow-auto">
            {skills.length ? skills.map((skill) => (
              <div key={skill.topic} className="border-t border-line/30 pt-2">
                <div className="flex flex-wrap justify-between gap-2 font-mono text-[8px]">
                  <span className="text-iris uppercase">{skill.topic.replaceAll("_", " ")}</span>
                  <span className={skill.available ? "text-mint" : "text-amber-200"}>
                    {skill.available ? "ALLOWLISTED" : "UNAVAILABLE"}
                  </span>
                </div>
                <div className="mt-1 text-[9px] text-muted">
                  {skill.skill_id ?? "no skill substituted"} · {skill.skill_title ?? "unresolved"}
                </div>
                <div className="mt-1 font-mono text-[7px] text-muted/70">
                  {skill.agent_pool ?? "existing worker registry"} · new agents {String(skill.new_agents_created ?? false)} · new skills {String(skill.new_skills_created ?? false)}
                </div>
              </div>
            )) : <p className="font-mono text-[9px] text-muted">DATA UNAVAILABLE · no research workflow metadata</p>}
          </div>
        </div>

        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Provider capability & runtime quality</h3>
          <div className="mt-2 max-h-64 space-y-1 overflow-auto">
            {providers.length ? providers.map((provider) => (
              <div key={provider.name} className="border-t border-line/30 pt-1 font-mono text-[8px]">
                <div className="flex flex-wrap justify-between gap-2">
                  <span className="text-ink">{provider.name}</span>
                  <span className={statusTone(provider.runtime_health)}>
                    {(provider.runtime_health ?? "not_observed").toUpperCase()}
                  </span>
                </div>
                <div className="text-muted">
                  {provider.access_mode ?? "declared"} · {provider.runtime_observations ?? 0} observations
                </div>
                <div className="text-muted/80">
                  {(provider.observations ?? []).join(", ") || "no observations declared"}
                </div>
              </div>
            )) : <p className="font-mono text-[9px] text-muted">DATA UNAVAILABLE</p>}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">External integration boundary</h3>
          <div className="mt-2 space-y-2">
            {integrations.length ? integrations.map((integration) => (
              <div key={integration.name} className="border-t border-line/30 pt-2">
                <div className="flex flex-wrap justify-between gap-2 font-mono text-[8px]">
                  <span className="text-ink">{integration.label}</span>
                  <span className={integration.connection_verified ? "text-mint" : "text-amber-200"}>
                    {integration.connection_verified ? "VERIFIED" : "NOT VERIFIED"}
                  </span>
                </div>
                <div className="mt-1 font-mono text-[8px] text-muted">
                  credential present {String(integration.credential_configured)} · connection verified {String(integration.connection_verified)}
                </div>
                <p className="mt-1 text-[8px] leading-relaxed text-muted">{integration.boundary}</p>
              </div>
            )) : <p className="font-mono text-[9px] text-muted">DATA UNAVAILABLE</p>}
          </div>
        </div>

        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Tredye & Exocharts boundary</h3>
          <div className="mt-2 space-y-2 text-[8px] leading-relaxed text-muted">
            <p>{data?.providers?.quality?.notes?.tredye ?? "Tredye endpoints are not used."}</p>
            <p>{data?.providers?.quality?.notes?.exocharts ?? "No authorized Exocharts server market-data API is established."}</p>
            <p>No broker credentials, wallet signing, order routing or execution is exposed to this terminal.</p>
          </div>
        </div>
      </div>
    </section>
  );
}