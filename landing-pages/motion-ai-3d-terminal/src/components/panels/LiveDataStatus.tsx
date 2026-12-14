"use client";

import { useHealth, useLiveFeed, useQuotes, useSkills } from "@/lib/api/hooks";

/** Loading / empty / error states for the unified data layer. */
export function LiveDataStatus() {
  const quotes = useQuotes();
  const skills = useSkills();
  const health = useHealth();
  const { status, quotes: wsQuotes } = useLiveFeed();

  const rows: Array<{ label: string; state: string; value: string; ok: boolean }> = [
    {
      label: "QUOTES",
      state: quotes.data?.state ?? "loading",
      value: quotes.data?.data?.length ? `${quotes.data.data.length} verified` : "none",
      ok: quotes.data?.state === "ready",
    },
    {
      label: "SKILLS",
      state: skills.data?.state ?? "loading",
      value: skills.data?.data?.length ? `${skills.data.data.length} catalogued` : "none",
      ok: skills.data?.state === "ready",
    },
    {
      label: "HEALTH",
      state: health.data?.state ?? "loading",
      value: health.data?.data?.ok ? "healthy" : "degraded",
      ok: health.data?.state === "ready" && health.data.data?.ok === true,
    },
    {
      label: "WEBSOCKET",
      state: status.connected ? (status.stale ? "stale" : "live") : status.reconnecting ? "reconnecting" : "offline",
      value: wsQuotes.length ? `${wsQuotes.length} tickers · ${status.detail ?? ""}` : (status.detail ?? "unknown"),
      ok: status.connected && !status.stale,
    },
  ];

  return (
    <section className="inst-panel" aria-label="Unified data layer status">
      <div className="inst-head">
        <span className="inst-title mono">Unified Data Layer</span>
        <span className="mono text-[8.5px] text-muted uppercase">5s poll · ws fallback</span>
      </div>
      <div className="inst-body">
        {rows.map((row) => (
          <div key={row.label} className="cb-card mono">
            <div className="flex items-center justify-between gap-2">
              <span className="text-muted">{row.label}</span>
              <span style={{ color: row.ok ? "#10b981" : row.state === "error" ? "#ef4444" : "#f59e0b" }}>
                {row.state.toUpperCase()} · {row.value}
              </span>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
