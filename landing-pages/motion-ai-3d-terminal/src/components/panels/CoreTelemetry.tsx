"use client";

import type { AgentStats, AgentView, SignalView } from "@/lib/types";
import { FOCUS_COLOR } from "@/lib/ui";

export function CoreTelemetry({
  stats,
  leaderboard,
  signals,
  onOpenAgent,
}: {
  stats: AgentStats;
  leaderboard: AgentView[];
  signals: SignalView[];
  onOpenAgent: (id: number) => void;
}) {
  const bullish = signals.filter((signal) => signal.direction === "bullish").length;
  const ratio = signals.length > 0 ? Math.round((bullish / signals.length) * 100) : 50;

  return (
    <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
      <Tile
        label="Verified agent records"
        value={stats.total > 0 ? stats.total.toLocaleString() : "—"}
        hint={stats.total > 0 ? `${stats.active + stats.scanning} active · ${stats.riskHold} risk-hold` : "Agent telemetry unavailable"}
        accent="#a78bfa"
      />
      <Tile
        label="Research throughput"
        value={stats.totalSignals > 0 ? (stats.totalSignals / 1000).toFixed(1) + "k" : "—"}
        hint={stats.totalSignals > 0 ? `${Math.round(stats.avgLatency)}ms avg latency` : "Verified activity unavailable"}
        accent="#4fe6d8"
      />
      <Tile
        label="Signal distribution"
        value={signals.length > 0 ? `${ratio}% / ${100 - ratio}%` : "— / —"}
        hint={signals.length > 0 ? `${signals.length} verified signals` : "Verified signals unavailable"}
        accent="#c4b5fd"
        bar={signals.length > 0 ? ratio : undefined}
      />
      <div className="panel rounded-lg px-2.5 py-2">
        <div className="flex items-center justify-between">
          <span className="label">Agent leaderboard</span>
          <span className="font-mono text-[8px] tracking-[0.1em] text-iris/70 uppercase">acc</span>
        </div>
        <div className="mt-1 space-y-1">
          {leaderboard.length === 0 ? <span className="font-mono text-[8px] text-muted">verified records unavailable</span> : null}
          {leaderboard.slice(0, 3).map((agent, index) => (
            <button
              key={agent.id}
              type="button"
              onClick={() => onOpenAgent(agent.id)}
              className="flex w-full items-center gap-1.5 text-left"
            >
              <span className="font-mono text-[8px] text-muted/70">0{index + 1}</span>
              <span
                className="h-1 w-1 shrink-0 rounded-full"
                style={{ background: FOCUS_COLOR[agent.focus] ?? "#7c879e" }}
              />
              <span className="truncate font-mono text-[9px] text-ink/75 hover:text-iris">{agent.codename}</span>
              <span className="ml-auto font-mono text-[9px] tabular-nums text-mint/80">{agent.accuracy === null ? "—" : agent.accuracy.toFixed(1)}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

function Tile({
  label,
  value,
  hint,
  accent,
  bar,
}: {
  label: string;
  value: string;
  hint: string;
  accent: string;
  bar?: number;
}) {
  return (
    <div className="panel relative overflow-hidden rounded-lg px-2.5 py-2">
      <span className="absolute inset-x-0 top-0 h-px" style={{ background: `linear-gradient(90deg, transparent, ${accent}88, transparent)` }} />
      <div className="flex items-center justify-between">
        <span className="label">{label}</span>
        <span className="h-1 w-1 rounded-full" style={{ background: accent, boxShadow: `0 0 6px ${accent}` }} />
      </div>
      <div className="mt-0.5 font-mono text-[16px] font-semibold tabular-nums" style={{ color: accent }}>
        {value}
      </div>
      <div className="truncate font-mono text-[8px] tracking-[0.08em] text-muted/80 uppercase">{hint}</div>
      {typeof bar === "number" ? (
        <div className="mt-1 flex h-[2px] w-full overflow-hidden rounded-full bg-white/[0.06]">
          <div className="h-full" style={{ width: `${bar}%`, background: "#5fe6a6" }} />
          <div className="h-full flex-1" style={{ background: "#fd7f95" }} />
        </div>
      ) : null}
    </div>
  );
}
