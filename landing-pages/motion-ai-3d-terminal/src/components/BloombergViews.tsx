"use client";

import { useMemo, type ReactNode } from "react";
import { AgentDirectory } from "@/components/panels/AgentDirectory";
import { LiveChartLite } from "@/components/panels/LiveChartLite";
import { LiveMicrostructure } from "@/components/panels/LiveMicrostructure";
import { useDerivedSignals, useHealth, useLiveFeed, useMicrostructure, useQuotes, useSkills } from "@/lib/api/hooks";
import type { NormalizedQuote } from "@/lib/api/types";

export const BLOOMBERG_VIEWS = ["terminal", "heatmap", "exochart", "feeds", "agents"] as const;
export type BloombergView = (typeof BLOOMBERG_VIEWS)[number];

const VIEW_LABELS: Record<BloombergView, string> = {
  terminal: "F1 TERMINAL",
  heatmap: "F2 HEATMAP",
  exochart: "F3 EXOCHART",
  feeds: "F4 FEEDS",
  agents: "F5 AGENTS",
};

export type DataTruth = "LIVE" | "DELAYED" | "HISTORICAL" | "STALE" | "UNAVAILABLE";

function truthColor(state: DataTruth): string {
  if (state === "LIVE") return "#10b981";
  if (state === "DELAYED" || state === "HISTORICAL") return "#38bdf8";
  if (state === "STALE") return "#f59e0b";
  return "#ef4444";
}

function Panel({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <section className="inst-panel" aria-label={title}>
      <div className="inst-head">
        <span className="inst-title mono">{title}</span>
        {subtitle ? <span className="mono text-[8.5px] text-muted uppercase">{subtitle}</span> : null}
      </div>
      <div className="inst-body">{children}</div>
    </section>
  );
}

export function BloombergNav({ view, onChange }: { view: BloombergView; onChange: (view: BloombergView) => void }) {
  return (
    <nav className="flex flex-wrap items-center gap-1 border-b border-line/70 bg-carbon px-3 py-1.5" aria-label="Terminal views">
      {BLOOMBERG_VIEWS.map((item) => (
        <button
          key={item}
          type="button"
          onClick={() => onChange(item)}
          aria-current={view === item ? "page" : undefined}
          className={`rounded-sm border px-2.5 py-1 font-mono text-[10px] tracking-[0.1em] uppercase transition ${
            view === item
              ? "border-iris bg-iris/15 font-bold text-iris-bright"
              : "border-line bg-panel/70 text-muted hover:border-line-bright hover:text-ink"
          }`}
        >
          {VIEW_LABELS[item]}
        </button>
      ))}
      <span className="ml-auto font-mono text-[8.5px] uppercase tracking-[0.12em] text-muted/70">
        research only · no execution
      </span>
    </nav>
  );
}

function HeatmapView() {
  const quotes = useQuotes();
  const groups = useMemo(() => {
    const rows = quotes.data?.data ?? [];
    const grouped = new Map<string, NormalizedQuote[]>();
    for (const quote of rows) grouped.set(quote.marketGroup, [...(grouped.get(quote.marketGroup) ?? []), quote]);
    return [...grouped.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [quotes.data]);

  if (quotes.data?.state === "loading") return <Panel title="Multi-Asset Heatmap" subtitle="loading"><p className="font-mono text-[10px] text-muted">Loading verified quotes…</p></Panel>;
  if (quotes.data?.state === "error") return <Panel title="Multi-Asset Heatmap" subtitle="error"><p className="font-mono text-[10px] text-rose">Quote feed unavailable: {quotes.data?.detail ?? "unknown"}</p></Panel>;
  if (groups.length === 0) return <Panel title="Multi-Asset Heatmap" subtitle="empty"><p className="font-mono text-[10px] text-muted">No verified quote observations to colour-grade.</p></Panel>;

  return (
    <div className="space-y-2">
      {groups.map(([group, items]) => (
        <Panel key={group} title={group.toUpperCase()} subtitle={`${items.length} observations`}>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-6">
            {items.map((quote) => {
              const change = quote.changePct ?? 0;
              const state: DataTruth = quote.status === "LIVE" ? "LIVE" : quote.status === "DELAYED" ? "DELAYED" : quote.status === "HISTORICAL" ? "HISTORICAL" : "UNAVAILABLE";
              const bg = change > 2 ? "rgba(16,185,129,.45)" : change > 0 ? "rgba(16,185,129,.2)" : change < -2 ? "rgba(239,68,68,.45)" : change < 0 ? "rgba(239,68,68,.2)" : "rgba(148,163,184,.14)";
              return (
                <div key={`${quote.symbol}-${quote.source ?? ""}`} className="rounded-sm border border-line/70 p-2" style={{ background: bg }}>
                  <div className="font-mono text-[10px] font-bold text-ink">{quote.symbol}</div>
                  <div className="font-mono text-[11px] tabular-nums text-ink">{quote.last !== null ? quote.last.toLocaleString() : "—"}</div>
                  <div className="font-mono text-[9px] tabular-nums" style={{ color: change >= 0 ? "#10b981" : "#ef4444" }}>{quote.changePct !== null ? `${change >= 0 ? "+" : ""}${change.toFixed(2)}%` : "—"}</div>
                  <div className="mt-1 font-mono text-[8px] uppercase" style={{ color: truthColor(state) }}>{state} · {quote.source ?? "unattributed"}</div>
                </div>
              );
            })}
          </div>
        </Panel>
      ))}
    </div>
  );
}

function ExochartView() {
  return (
    <div className="grid grid-cols-1 gap-2 xl:grid-cols-2">
      <LiveChartLite symbol="BTCUSD" interval="4h" />
      <LiveMicrostructure symbol="BTCUSD" />
      <Panel title="Footprint Provenance" subtitle="truth boundary">
        <p className="font-mono text-[10px] leading-relaxed text-muted">
          <strong className="text-amber">OHLCV-derived estimates</strong> (candle buy/sell volume split, POC, CVD) are
          estimates computed from bars and are labelled as such. Only the L2 depth and Time &amp; Sales panels carry
          genuine trade-level/venue data. No estimate is presented as broker or execution data.
        </p>
      </Panel>
    </div>
  );
}

function FeedsView() {
  const health = useHealth();
  const quotes = useQuotes();
  const skills = useSkills();
  const signals = useDerivedSignals();
  const book = useMicrostructure("BTCUSD");
  const feed = useLiveFeed();
  const rows: Array<{ name: string; url: string; state: DataTruth; detail: string }> = [
    { name: "Backend health", url: "/api/health", state: health.data?.state === "ready" ? "LIVE" : "UNAVAILABLE", detail: health.data?.detail ?? "checked" },
    { name: "Five-market quotes", url: "/api/five-market", state: quotes.data?.state === "ready" ? "LIVE" : quotes.data?.state === "error" ? "UNAVAILABLE" : "STALE", detail: `${quotes.data?.data?.length ?? 0} verified quotes` },
    { name: "Skill catalog", url: "/api/skills", state: skills.data?.state === "ready" ? "LIVE" : "UNAVAILABLE", detail: `${skills.data?.data?.length ?? 0} skills` },
    { name: "Derived research signals", url: "/api/signals/live", state: signals.data?.state === "ready" ? "HISTORICAL" : "UNAVAILABLE", detail: `${signals.data?.data?.length ?? 0} derived records` },
    { name: "Binance L2 / trades", url: "/api/microstructure", state: book.data?.state === "ready" ? "LIVE" : "UNAVAILABLE", detail: `${book.data?.data?.trades.length ?? 0} trades` },
    { name: "Public WebSocket", url: "wss://stream.binance.com", state: feed.status.connected ? (feed.status.stale ? "STALE" : "LIVE") : "UNAVAILABLE", detail: feed.status.detail ?? "unknown" },
  ];
  return (
    <Panel title="Approved Data Endpoints" subtitle="no arbitrary proxy URLs">
      <div className="space-y-1">
        {rows.map((row) => (
          <div key={row.name} className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-line/70 bg-panel/50 px-2 py-1.5">
            <div className="min-w-0">
              <div className="font-mono text-[10px] font-bold text-ink">{row.name}</div>
              <div className="truncate font-mono text-[9px] text-muted">{row.url} · {row.detail}</div>
            </div>
            <span className="font-mono text-[9px] uppercase" style={{ color: truthColor(row.state) }}>{row.state}</span>
          </div>
        ))}
      </div>
      <p className="m-0 font-mono text-[9px] leading-relaxed text-muted">Only the allowlisted endpoints above are available. No caller-controlled upstream URL is accepted by this terminal.</p>
    </Panel>
  );
}

export function BloombergViews({ view, onOpenAgent, agentTotal }: { view: BloombergView; onOpenAgent: (id: number) => void; agentTotal: number }) {
  if (view === "heatmap") return <HeatmapView />;
  if (view === "exochart") return <ExochartView />;
  if (view === "feeds") return <FeedsView />;
  if (view === "agents") {
    return (
      <div className="grid grid-cols-1 gap-2 xl:grid-cols-[minmax(0,1fr)_360px]">
        <Panel title="Agent Template Registry" subtitle="550 templates · shared core">
          <AgentDirectory onOpenAgent={onOpenAgent} agentTotal={agentTotal} />
        </Panel>
        <SkillsSummary />
      </div>
    );
  }
  return null;
}

function SkillsSummary() {
  const skills = useSkills();
  const rows = skills.data?.data ?? [];
  return (
    <Panel title="Research Skills" subtitle={skills.data?.state ?? "loading"}>
      {skills.data?.state === "loading" ? <p className="font-mono text-[10px] text-muted">Loading catalog…</p>
        : skills.data?.state === "error" ? <p className="font-mono text-[10px] text-rose">Catalog unavailable: {skills.data?.detail ?? "unknown"}</p>
        : rows.length === 0 ? <p className="font-mono text-[10px] text-muted">No catalogued skills.</p>
        : (
          <div className="max-h-[420px] space-y-1 overflow-y-auto">
            {rows.slice(0, 60).map((skill) => (
              <div key={skill.id} className="rounded-sm border border-line/70 bg-panel/40 px-2 py-1">
                <div className="font-mono text-[10px] font-semibold text-ink">{skill.name || skill.id}</div>
                <div className="font-mono text-[8px] uppercase text-muted">{skill.domain || skill.mode}</div>
              </div>
            ))}
          </div>
        )}
    </Panel>
  );
}
