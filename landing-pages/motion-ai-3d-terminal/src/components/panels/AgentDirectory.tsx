"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FocusBadge, PanelHeader, StatusPill } from "@/components/ui";
import { queryAgents } from "@/lib/agentRegistry";
import type { AgentView } from "@/lib/types";
import type { AgentRuntimeTelemetryView, AgentTelemetrySnapshot } from "@/lib/agentTelemetry";

type AgentListResponse = {
  items: AgentView[];
  total: number;
  page: number;
  perPage: number;
  totalPages: number;
  dataOrigin?: string;
};

const FOCUS_FILTERS = [
  { key: "all", label: "all" },
  { key: "gold", label: "gold" },
  { key: "forex", label: "fx" },
  { key: "us", label: "usa" },
  { key: "india", label: "india" },
  { key: "crypto", label: "crypto" },
  { key: "macro", label: "macro" },
];

export function AgentDirectory({
  onOpenAgent,
  agentTotal,
  agents,
  telemetry,
}: {
  onOpenAgent: (id: number) => void;
  agentTotal: number;
  /** Live views derived client-side from verified quotes (agentRuntime.ts). */
  agents?: AgentView[];
  /** Real persisted backend operational telemetry (/api/agents/telemetry). */
  telemetry?: AgentTelemetrySnapshot | null;
}) {
  const [query, setQuery] = useState("");
  const [focus, setFocus] = useState("all");
  const [status, setStatus] = useState("all");
  const [sort, setSort] = useState("name");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<AgentListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [unavailable, setUnavailable] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const params = useMemo(() => ({
    q: query,
    focus,
    status,
    sort,
    page,
    perPage: 12,
  }), [query, focus, status, sort, page]);

  /** Live mode: derive the page client-side from the runtime views. */
  const derived = useMemo(() => (
    agents ? queryAgents(agents, params, "derived-verified-quotes") : null
  ), [agents, params]);

  const load = useCallback(async () => {
    if (agents) { setLoading(false); return; }
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    try {
      const search = new URLSearchParams({
        q: query,
        focus,
        status,
        sort,
        page: String(page),
        perPage: "12",
      });
      const response = await fetch(`/api/agents?${search.toString()}`, { signal: controller.signal });
      if (!response.ok) { setUnavailable(true); setData({items:[],total:0,page:1,perPage:12,totalPages:0}); return; }
      setUnavailable(false);
      const payload = (await response.json()) as AgentListResponse;
      setData(payload);
    } catch (error) {
      if ((error as Error).name !== "AbortError") console.error(error);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [agents, focus, page, query, sort, status]);

  useEffect(() => {
    if (agents) return;
    const timer = setTimeout(load, query ? 260 : 0);
    return () => clearTimeout(timer);
  }, [load, agents, query]);

  useEffect(() => {
    return () => abortRef.current?.abort();
  }, []);

  const items = derived?.items ?? data?.items ?? [];
  const totalPages = derived?.totalPages ?? data?.totalPages ?? 1;
  const total = unavailable ? 0 : derived?.total ?? data?.total ?? agentTotal;
  const liveDerived = derived !== null && !unavailable;
  const telemetryByWorker = useMemo(() => {
    const map = new Map<string, AgentRuntimeTelemetryView>();
    for (const entry of telemetry?.agents ?? []) {
      map.set(entry.workerId, entry);
    }
    return map;
  }, [telemetry]);
  const telemetryStatus = telemetry?.telemetryStatus ?? "UNAVAILABLE";
  const supHb = telemetry?.supervisorHeartbeat ?? null;

  return (
    <div className="panel flex h-[540px] flex-col overflow-hidden rounded-xl">
      <PanelHeader
        title="Agent Grid"
        subtitle={liveDerived
        ? `${total.toLocaleString()} AGENTS · SHARED CORE · STATUS DERIVED FROM VERIFIED QUOTES`
        : unavailable ? "Agent records unavailable" : data?.dataOrigin ? `${total.toLocaleString()} template profiles · shared core · no execution records` : `${total.toLocaleString()} verified agent records`}
        accent="#f5a400"
        right={
          <span className="flex items-center gap-1.5 text-[10px] tracking-[0.08em] uppercase">
            <span className={`h-1.5 w-1.5 rounded-full ${loading ? "animate-pulse-soft" : ""}`} style={{ background: loading ? "#f5a400" : liveDerived || !unavailable ? "#089981" : "#F23645" }} />
            <span className="text-muted">{loading ? "checking" : unavailable ? "unavailable" : liveDerived ? "derived live" : "connected"}</span>
          </span>
        }
      />

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/60 bg-black/25 px-3 py-1 font-mono text-[8.5px] tracking-[0.08em] uppercase">
        <span style={{ color: telemetryStatus === "AVAILABLE" ? "#089981" : telemetryStatus === "STALE" ? "#f59e0b" : "#94a3b8" }}>
          RUNTIME TELEMETRY: {telemetryStatus}
          {supHb ? ` · ${supHb.instanceId} (${supHb.health})` : ""}
        </span>
        <span className="text-muted">
          {telemetry && telemetry.persistedTaskAgents > 0
            ? `${telemetry.persistedTaskAgents} AGENT${telemetry.persistedTaskAgents === 1 ? "" : "S"} WITH REAL TASKS`
            : "NO PERSISTED AGENT TASKS"}
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-1.5 border-b border-line/60 px-3 py-2">
        <div className="relative min-w-[160px] flex-1">
          <span className="pointer-events-none absolute top-1/2 left-2 -translate-y-1/2 font-mono text-[10px] text-muted/70">⌕</span>
          <input
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(1);
            }}
            placeholder="search verified agent records"
            className="w-full rounded-sm border border-line/80 bg-black/30 py-1 pr-2 pl-6 font-mono text-[10px] tracking-wide text-ink placeholder:text-muted/80 focus:border-iris/50 focus:outline-none"
          />
        </div>
        <select
          value={sort}
          onChange={(event) => {
            setSort(event.target.value);
            setPage(1);
          }}
          className="rounded-sm border border-line/80 bg-black/30 px-1.5 py-1 font-mono text-[9px] tracking-[0.08em] text-muted uppercase focus:border-iris/50 focus:outline-none"
        >
          <option value="name">sort · name</option>
        </select>
        <select
          value={status}
          onChange={(event) => {
            setStatus(event.target.value);
            setPage(1);
          }}
          className="rounded-sm border border-line/80 bg-black/30 px-1.5 py-1 font-mono text-[9px] tracking-[0.08em] text-muted uppercase focus:border-iris/50 focus:outline-none"
        >
          <option value="all">status · all</option>
          <option value="active">active</option>
          <option value="scanning">scanning</option>
          <option value="debating">debating</option>
          <option value="idle">idle</option>
          <option value="risk-hold">risk-hold</option>
          <option value="template">template</option>
        </select>
      </div>

      <div className="flex flex-wrap gap-1 border-b border-line/60 px-3 py-1.5">
        {FOCUS_FILTERS.map((filter) => {
          const active = focus === filter.key;
          return (
            <button
              key={filter.key}
              type="button"
              onClick={() => {
                setFocus(filter.key);
                setPage(1);
              }}
              className="rounded-sm border px-1.5 py-[2px] text-[10px] tracking-[0.08em] uppercase transition-colors"
              style={{
                color: active ? "#fbbf24" : "#94a3b8",
                borderColor: active ? "rgba(245,158,11,.55)" : "rgba(43,52,70,0.7)",
                background: active ? "rgba(245,158,11,.12)" : "transparent",
              }}
            >
              {filter.label}
            </button>
          );
        })}
      </div>

      <div className="flex-1 overflow-auto">
        <table className="w-full border-collapse text-left">
          <thead className="sticky top-0 z-10 bg-panel-2/95 backdrop-blur">
            <tr className="font-mono text-[8px] tracking-[0.14em] text-muted uppercase">
              <th className="px-3 py-1.5 font-medium">Agent</th>
              <th className="hidden px-2 py-1.5 font-medium md:table-cell">Mandate</th>
              <th className="px-2 py-1.5 font-medium">Desk</th>
              <th className="hidden px-2 py-1.5 font-medium lg:table-cell">Model</th>
              <th className="px-2 py-1.5 font-medium">Status</th>
              <th className="px-2 py-1.5 font-medium">Source status</th>
            </tr>
          </thead>
          <tbody>
            {items.map((agent) => {
              const runtime = telemetryByWorker.get(agent.callsign);
              const runtimeLabel = runtime && runtime.status === "AVAILABLE"
                ? runtime.llmResultAvailable
                  ? `${runtime.llmModel ?? runtime.llmProvider ?? "LLM"} · ${runtime.taskCount} task${runtime.taskCount === 1 ? "" : "s"}`
                  : `${runtime.latestResultStatus ?? runtime.latestTaskStatus ?? "task"} · ${runtime.taskCount}`
                : null;
              return (
                <tr
                  key={agent.id}
                  onClick={() => onOpenAgent(agent.id)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") onOpenAgent(agent.id);
                  }}
                  tabIndex={0}
                  className="group cursor-pointer border-t border-line/40 transition-colors hover:bg-white/[0.035] focus:bg-white/[0.05] focus:outline-none"
                >
                  <td className="px-3 py-1.5">
                    <div className="flex items-center gap-1.5">
                      <span className="grid h-4 w-4 shrink-0 place-items-center rounded-[3px] border border-line text-[7.5px] text-muted">
                        {agent.codename.slice(0, 2)}
                      </span>
                      <div className="min-w-0">
                        <div className="truncate text-[11px] text-ink/90 group-hover:text-iris">{agent.codename}</div>
                        <div className="truncate text-[9px] text-muted/70">{agent.callsign}</div>
                      </div>
                    </div>
                  </td>
                  <td className="hidden max-w-[170px] px-2 py-1.5 md:table-cell">
                    <div className="truncate text-[10px] text-ink/70">{agent.role}</div>
                    <div className="truncate text-[9px] text-muted/70">{agent.specialty}</div>
                  </td>
                  <td className="px-2 py-1.5">
                    <FocusBadge focus={agent.focus} />
                  </td>
                  <td className="hidden px-2 py-1.5 lg:table-cell">
                    <span className="text-[10px] text-muted">{agent.model}</span>
                    <div className="text-[9px] text-muted/80">gen-{agent.generation}</div>
                  </td>
                  <td className="px-2 py-1.5">
                    <StatusPill status={agent.status} />
                  </td>
                  <td className="px-2 py-1.5 text-[10px] text-muted" title={runtime?.latestSummaryExcerpt ?? agent.provenance ?? undefined}>
                    {runtimeLabel ? (
                      <span style={{ color: runtime?.llmResultAvailable ? "#089981" : "#f59e0b" }}>
                        {runtimeLabel}
                      </span>
                    ) : (
                      agent.provenance ?? "template registry"
                    )}
                  </td>
                </tr>
              );
            })}
            {!loading && items.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-3 py-8 text-center font-mono text-[10px] tracking-[0.12em] text-muted uppercase">
                  {unavailable ? "agent records unavailable" : "no agent records match this filter"}
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
        {loading && items.length === 0 ? (
          <div className="space-y-1 p-3">
            {Array.from({ length: 6 }).map((_, index) => (
              <div key={index} className="h-7 animate-pulse rounded-sm bg-white/[0.03]" />
            ))}
          </div>
        ) : null}
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-line/70 bg-black/20 px-3 py-1.5">
        <span className="font-mono text-[8.5px] tracking-[0.1em] text-muted uppercase">
          page {data?.page ?? page} / {totalPages}
        </span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => setPage((value) => Math.max(1, value - 1))}
            className="rounded-sm border border-line/80 px-2 py-[2px] font-mono text-[9px] tracking-[0.1em] text-muted uppercase transition-colors hover:text-iris disabled:opacity-30"
          >
            prev
          </button>
          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => setPage((value) => Math.min(totalPages, value + 1))}
            className="rounded-sm border border-line/80 px-2 py-[2px] font-mono text-[9px] tracking-[0.1em] text-muted uppercase transition-colors hover:text-iris disabled:opacity-30"
          >
            next
          </button>
          <span className="ml-1 font-mono text-[8.5px] text-muted/70">12 / page</span>
        </div>
      </div>
    </div>
  );
}
