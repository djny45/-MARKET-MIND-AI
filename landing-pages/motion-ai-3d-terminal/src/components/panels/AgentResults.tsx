"use client";

/**
 * Agent Results — what each AI agent currently reports, one row per agent.
 *
 * Status/latency/signal counts are derived live from the verified
 * five-market quotes (see agentRuntime.ts) with provenance
 * 'derived: verified quotes'. Nothing here is simulated or seeded.
 */
import { FocusBadge } from "@/components/ui";
import type { AgentView } from "@/lib/types";

export function AgentResults({
  agents,
  onOpenAgent,
  total,
}: {
  agents: AgentView[] | null;
  onOpenAgent?: (id: number) => void;
  total?: number | null;
}) {
  const rows = [...(agents ?? [])].sort((a, b) => (b.signalsCount ?? 0) - (a.signalsCount ?? 0));
  return (
    <section className="inst-panel" aria-label="Agent results" data-testid="agent-results">
      <div className="inst-head">
        <span className="inst-title mono">Agent Results</span>
        <span className="mono text-[8.5px] tracking-[0.14em] text-muted uppercase">
          {rows.length}/{total ?? rows.length ?? "—"} · derived from verified quotes
        </span>
      </div>
      <div className="inst-body">
        {agents === null ? (
          <p className="m-0 font-mono text-[10px] text-muted">Deriving agent status from verified quotes…</p>
        ) : rows.length === 0 ? (
          <p className="m-0 font-mono text-[10px] text-muted">No agent activity — the verified feeds are quiet right now.</p>
        ) : (
          <table className="w-full border-collapse font-mono text-[9px] tabular-nums">
            <thead>
              <tr className="border-b border-line/60 text-left text-muted uppercase">
                <th className="py-1 pr-2 font-normal">agent</th>
                <th className="py-1 pr-2 font-normal">focus</th>
                <th className="py-1 pr-2 font-normal">status</th>
                <th className="py-1 pr-2 font-normal">signals</th>
                <th className="py-1 pr-2 font-normal">latency</th>
                <th className="py-1 font-normal">provenance</th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, 25).map((agent) => (
                <tr key={agent.id} className="border-b border-line/30">
                  <td className="py-1 pr-2">
                    <button
                      type="button"
                      className="text-left text-foreground hover:underline"
                      onClick={() => onOpenAgent?.(agent.id)}
                    >
                      {agent.callsign}
                    </button>{" "}
                    <span className="text-muted">{agent.codename}</span>
                  </td>
                  <td className="py-1 pr-2">
                    <FocusBadge focus={agent.focus} compact />
                  </td>
                  <td className="py-1 pr-2" style={{ color: agent.status === "active" ? "#089981" : agent.status === "debating" ? "#f5a400" : "var(--muted)" }}>
                    {agent.status}
                  </td>
                  <td className="py-1 pr-2">{agent.signalsCount ?? 0}</td>
                  <td className="py-1 pr-2 text-muted">{agent.latencyMs === null ? "—" : `${Math.round(agent.latencyMs / 1000)}s`}</td>
                  <td className="py-1 text-[8px] text-muted/80">{agent.provenance ?? "template"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="mt-2 mb-0 font-mono text-[8.5px] uppercase tracking-[0.1em] text-muted">
          derived: verified quotes · per-agent status, signal counts and measured latency · no simulated agents
        </p>
      </div>
    </section>
  );
}
