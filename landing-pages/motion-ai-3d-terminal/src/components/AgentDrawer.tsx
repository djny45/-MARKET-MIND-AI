"use client";

import { useEffect, useState } from "react";
import { DirectionPill, FocusBadge, Meter, StatusPill } from "@/components/ui";
import { FOCUS_COLOR, focusLabel, formatUtcClock } from "@/lib/ui";
import type { AgentView, SignalView } from "@/lib/types";
import type {
  AgentProposalView,
  AgentRuntimeTelemetryView,
  AgentSelfModelView,
  AgentTelemetrySnapshot,
} from "@/lib/agentTelemetry";

type AgentDetail = {
  agent: AgentView;
  signals: SignalView[];
  events: { id: number; kind: string; message: string; createdAt: string }[];
};

export function AgentDrawer({ agentId, onClose }: { agentId: number | null; onClose: () => void }) {
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [runtime, setRuntime] = useState<AgentRuntimeTelemetryView | null>(null);
  const [selfModel, setSelfModel] = useState<AgentSelfModelView | null>(null);
  const [proposals, setProposals] = useState<AgentProposalView[]>([]);
  const [reviewingId, setReviewingId] = useState<string | null>(null);

  useEffect(() => {
    if (agentId === null) return;
    const controller = new AbortController();
    const workerId = `worker_${String(agentId).padStart(3, "0")}`;
    fetch(`/api/agents/${agentId}`, { signal: controller.signal })
      .then((response) => { if (!response.ok) { setUnavailable(true); setDetail(null); return null; } return response.json(); })
      .then((payload: AgentDetail | null) => { if (payload) { setDetail(payload); setUnavailable(false); } })
      .catch((error) => {
        if ((error as Error).name !== "AbortError") console.error(error);
      });
    fetch(`/api/agents/telemetry?workerId=${encodeURIComponent(workerId)}`, { signal: controller.signal, cache: "no-store" })
      .then((response) => (response.ok ? (response.json() as Promise<AgentTelemetrySnapshot>) : null))
      .then((payload) => {
        setRuntime(payload?.agents?.[0] ?? null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setRuntime(null);
      });
    fetch(`/api/agents/self?workerId=${encodeURIComponent(workerId)}`, { signal: controller.signal, cache: "no-store" })
      .then((response) => (response.ok ? (response.json() as Promise<AgentSelfModelView>) : null))
      .then((payload) => setSelfModel(payload?.available ? payload : null))
      .catch(() => {
        if (!controller.signal.aborted) setSelfModel(null);
      });
    fetch(`/api/agents/proposals?workerId=${encodeURIComponent(workerId)}`, { signal: controller.signal, cache: "no-store" })
      .then((response) => (response.ok ? (response.json() as Promise<{ available: boolean; proposals: AgentProposalView[] }>) : null))
      .then((payload) => setProposals(payload?.available ? payload.proposals : []))
      .catch(() => {
        if (!controller.signal.aborted) setProposals([]);
      });
    return () => controller.abort();
  }, [agentId]);

  async function handleProposalDecision(proposalId: string, decision: "approved" | "rejected") {
    setReviewingId(proposalId);
    try {
      const res = await fetch("/api/agents/proposals", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ proposalId, decision, reviewer: "terminal_operator" }),
      });
      if (res.ok) {
        setProposals((prev) =>
          prev.map((item) => (item.proposalId === proposalId ? { ...item, status: decision } : item)),
        );
      }
    } finally {
      setReviewingId(null);
    }
  }

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  if (agentId === null) return null;
  const current = detail && detail.agent.id === agentId ? detail : null;
  const agent = current?.agent;
  const accent = agent ? FOCUS_COLOR[agent.focus] ?? "#f5a400" : "#f5a400";

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <button
        type="button"
        aria-label="Close agent inspector"
        onClick={onClose}
        className="absolute inset-0 bg-black/65 backdrop-blur-sm"
      />
      <aside className="relative flex h-full w-full max-w-[430px] flex-col overflow-hidden border-l border-line bg-panel shadow-[0_0_80px_rgba(0,0,0,0.9)]">
        <div
          className="pointer-events-none absolute inset-x-0 top-0 h-40 opacity-50"
          style={{ background: `radial-gradient(ellipse at 50% -20%, ${accent}55, transparent 70%)` }}
        />
        <div className="relative flex items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <div className="label">agent inspector</div>
            <h2 className="mt-0.5 truncate font-mono text-lg font-semibold tracking-tight text-ink">
              {agent?.codename ?? "loading…"}
            </h2>
            <p className="truncate font-mono text-[10px] text-muted">
              {agent ? `${agent.callsign} · ${agent.role}` : "resolving neural profile"}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-sm border border-line px-2 py-1 font-mono text-[10px] text-muted transition-colors hover:border-iris/50 hover:text-iris"
          >
            esc ✕
          </button>
        </div>

        <div className="relative flex-1 overflow-y-auto px-4 py-3">
          {agent ? (
            <>
              <div className="flex flex-wrap items-center gap-1.5">
                <FocusBadge focus={agent.focus} />
                <StatusPill status={agent.status} />
                <span className="rounded-sm border border-line/80 px-1.5 py-[2px] font-mono text-[8.5px] tracking-[0.1em] text-muted">
                  {agent.model} · gen-{agent.generation}
                </span>
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2">
                <Stat label="Accuracy" value="not measured" accent={accent} />
                <Stat label="P&L" value="not available" accent="#a3a3a3" />
                <Stat label="Signals" value="not available" accent="#ffb224" />
                <Stat label="Inference" value="not measured" accent="#d4d4d4" />
              </div>

              <div className="mt-3 rounded-md border border-line/70 bg-black/25 p-2.5">
                <div className="flex items-center justify-between">
                  <span className="label">weighted confidence</span>
                  <span className="font-mono text-[10px]" style={{ color: accent }}>
                    {focusLabel(agent.focus)} desk
                  </span>
                </div>
                <div className="mt-1.5">
                  <div className="font-mono text-[9px] text-muted">Performance measurements unavailable</div>
                </div>
                <div className="mt-2 font-mono text-[9px] leading-relaxed text-muted">
                  mission · <span className="text-ink/75">{agent.specialty}</span>
                </div>
              </div>

              <div className="mt-4">
                <div className="label mb-1.5">recent signals</div>
                {(current?.signals.length ?? 0) === 0 ? (
                  <p className="rounded-sm border border-line/60 bg-white/[0.02] px-2 py-2 font-mono text-[9.5px] text-muted">
                    no published signals in the active window
                  </p>
                ) : (
                  <div className="space-y-1.5">
                    {(current?.signals ?? []).map((signal) => (
                      <div key={signal.id} className="rounded-sm border border-line/60 bg-white/[0.02] px-2 py-1.5">
                        <div className="flex items-center gap-1.5">
                          <DirectionPill direction={signal.direction} />
                          <span className="font-mono text-[10px] text-ink/90">{signal.symbol}</span>
                          <span className="ml-auto font-mono text-[8.5px] text-muted">{formatUtcClock(signal.createdAt)}</span>
                        </div>
                        <div className="mt-1 flex items-center gap-2 font-mono text-[8.5px] text-muted">
                          <span>conf {signal.confidence}%</span>
                          <span>tf {signal.timeframe}</span>
                          <span className="text-muted/80">unverified record · withheld</span>
                        </div>
                        <p className="mt-1 line-clamp-2 text-[9.5px] leading-relaxed text-muted/90">{signal.rationale}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="mt-4">
                <div className="label mb-1.5">operational telemetry</div>
                {runtime && runtime.status === "AVAILABLE" ? (
                  <div className="rounded-sm border border-line/70 bg-black/25 p-2.5 font-mono text-[9.5px] space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="text-muted">RESULT STATUS</span>
                      <span style={{ color: runtime.llmResultAvailable ? "#089981" : "#f59e0b" }}>
                        {runtime.latestResultStatus ?? runtime.latestTaskStatus ?? "UNKNOWN"}
                      </span>
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-muted">PERSISTED TASKS</span>
                      <span className="text-ink/85">{runtime.taskCount}</span>
                    </div>
                    {runtime.llmProvider || runtime.llmModel ? (
                      <div className="flex items-center justify-between">
                        <span className="text-muted">LLM</span>
                        <span className="text-ink/85">{[runtime.llmProvider, runtime.llmModel].filter(Boolean).join(" · ")}</span>
                      </div>
                    ) : null}
                    <div className="flex items-center justify-between">
                      <span className="text-muted">SELF-AUDIT</span>
                      <span style={{ color: runtime.latestAuditStatus === "passed" ? "#089981" : runtime.latestAuditStatus === "failed" ? "#f23645" : "#a3a3a3" }}>
                        {runtime.latestAuditStatus.toUpperCase()}
                      </span>
                    </div>
                    {runtime.latestSkillsUsed.length > 0 ? (
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-muted">SKILLS USED</span>
                        <span className="truncate text-ink/85">{runtime.latestSkillsUsed.join(", ")}</span>
                      </div>
                    ) : null}
                    {runtime.latestSummaryExcerpt ? (
                      <p className="mt-1.5 border-t border-line/50 pt-1.5 text-[9px] leading-relaxed text-ink/80">
                        {runtime.latestSummaryExcerpt}
                      </p>
                    ) : null}
                  </div>
                ) : (
                  <p className="rounded-sm border border-line/60 bg-white/[0.02] px-2 py-2 font-mono text-[9.5px] text-muted">
                    RUNTIME TELEMETRY: UNAVAILABLE (no persisted backend tasks)
                  </p>
                )}
              </div>

              <div className="mt-4">
                <div className="label mb-1.5">self-model (introspection)</div>
                {selfModel ? (
                  <div className="rounded-sm border border-line/70 bg-black/25 p-2.5 font-mono text-[9.5px] space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="text-muted">HEALTH</span>
                      <span style={{ color: selfModel.health === "healthy" ? "#089981" : "#f59e0b" }}>
                        {selfModel.health.toUpperCase()}
                      </span>
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-muted">LLM / NON-LLM</span>
                      <span className="text-ink/85">
                        {selfModel.llmResultsCount} / {selfModel.nonLlmResultsCount}
                      </span>
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-muted">TRACK RECORD</span>
                      <span className="text-ink/85">
                        {selfModel.calibrationScore !== null
                          ? `${(selfModel.calibrationScore * 100).toFixed(1)}% (${selfModel.scoredClaims} scored)`
                          : `uncalibrated (${selfModel.pendingClaims} pending)`}
                      </span>
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-muted">AUDIT PASS RATE</span>
                      <span className="text-ink/85">
                        {selfModel.auditPassRate !== null
                          ? `${(selfModel.auditPassRate * 100).toFixed(0)}%`
                          : "not audited"}
                      </span>
                    </div>
                    {selfModel.latestInputFreshness ? (
                      <div className="flex items-center justify-between">
                        <span className="text-muted">INPUT FRESHNESS</span>
                        <span className="text-ink/85">{selfModel.latestInputFreshness}</span>
                      </div>
                    ) : null}
                    {selfModel.uncertaintyStatement ? (
                      <p className="mt-1.5 border-t border-line/50 pt-1.5 text-[9px] leading-relaxed text-muted">
                        {selfModel.uncertaintyStatement}
                      </p>
                    ) : null}
                    {selfModel.missingEvidence.length > 0 ? (
                      <p className="text-[8.5px] text-amber-400/90">
                        missing evidence: {selfModel.missingEvidence.join(", ")}
                      </p>
                    ) : null}
                  </div>
                ) : (
                  <p className="rounded-sm border border-line/60 bg-white/[0.02] px-2 py-2 font-mono text-[9.5px] text-muted">
                    SELF-MODEL: UNAVAILABLE
                  </p>
                )}
              </div>

              <div className="mt-4">
                <div className="label mb-1.5">human review queue (proposals)</div>
                {proposals.length === 0 ? (
                  <p className="rounded-sm border border-line/60 bg-white/[0.02] px-2 py-2 font-mono text-[9.5px] text-muted">
                    no lesson or strategy proposals queued
                  </p>
                ) : (
                  <div className="space-y-1.5">
                    {proposals.map((prop) => (
                      <div key={prop.proposalId} className="rounded-sm border border-line/70 bg-black/25 p-2 font-mono text-[9px]">
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate font-semibold text-ink/90">{prop.title}</span>
                          <span className="shrink-0 text-[8.5px] text-amber-400">{prop.status}</span>
                        </div>
                        <p className="mt-1 text-muted/90">{prop.proposedAdjustment}</p>
                        {prop.status === "pending_review" ? (
                          <div className="mt-1.5 flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={reviewingId === prop.proposalId}
                              onClick={() => handleProposalDecision(prop.proposalId, "approved")}
                              className="rounded-sm border border-emerald-500/50 bg-emerald-500/15 px-2 py-0.5 text-[8.5px] text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-50"
                            >
                              approve
                            </button>
                            <button
                              type="button"
                              disabled={reviewingId === prop.proposalId}
                              onClick={() => handleProposalDecision(prop.proposalId, "rejected")}
                              className="rounded-sm border border-rose-500/50 bg-rose-500/15 px-2 py-0.5 text-[8.5px] text-rose-300 hover:bg-rose-500/25 disabled:opacity-50"
                            >
                              reject
                            </button>
                          </div>
                        ) : null}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="mt-4">
                <div className="label mb-1.5">agent activity</div>
                <div className="space-y-1">
                  {(current?.events.length ?? 0) === 0 ? (
                    <p className="font-mono text-[9.5px] text-muted">no telemetry captured yet</p>
                  ) : null}
                  {(current?.events ?? []).map((event) => (
                    <div key={event.id} className="flex items-start gap-2 font-mono text-[9px] leading-relaxed">
                      <span className="mt-[3px] h-1 w-1 shrink-0 rounded-full" style={{ background: accent }} />
                      <span className="text-muted/70">{formatUtcClock(event.createdAt)}</span>
                      <span className="text-ink/65">{event.message}</span>
                    </div>
                  ))}
                </div>
              </div>
            </>
          ) : (
            <div role="status" className="rounded-md border border-line/60 bg-white/[0.02] p-3 font-mono text-[10px] text-muted">
              {unavailable ? "Agent record unavailable: no verified record source is configured." : "Loading verified agent record…"}
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}

function Stat({ label, value, accent }: { label: string; value: string; accent: string }) {
  return (
    <div className="rounded-sm border border-line/70 bg-black/25 px-2 py-1.5">
      <div className="label">{label}</div>
      <div className="mt-0.5 font-mono text-[15px] font-semibold tabular-nums" style={{ color: accent }}>
        {value}
      </div>
    </div>
  );
}
