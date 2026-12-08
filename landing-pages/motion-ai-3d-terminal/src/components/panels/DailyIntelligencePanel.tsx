"use client";

import { useCallback, useEffect, useState } from "react";

type QualityScorecard = {
  observation_coverage?: number | null;
  usable_observations?: number;
  unavailable_observations?: number;
  stale_observations?: number;
  agent_participation?: number | null;
  data_labels_verified?: boolean;
  scorecard_note?: string;
};

type ArchiveRow = {
  cycle_id: string;
  revision: number;
  market_group: string;
  content_sha256: string;
  created_at: string;
  report?: {
    headline?: string;
    data_status?: string;
    status_label?: string;
    usable_count?: number;
    unavailable_count?: number;
    stale_count?: number;
    cycle_context?: {
      status?: string;
      quality_scorecard?: QualityScorecard;
      provider_reliability?: {
        providers?: Array<{
          provider?: string;
          health?: string;
          reliability_score?: number | null;
          observations?: number;
        }>;
      };
    };
  } | null;
  report_error?: string;
};

type DailyPayload = {
  status?: {
    mode?: string;
    archived_cycles?: number;
    latest_cycles?: Array<{ cycle_id: string; market_group: string; revision: number }>;
    execution?: { broker_execution?: boolean; real_money?: boolean };
  };
  archive?: { count?: number; rows?: ArchiveRow[] } | null;
  archive_error?: string | null;
};

function statusTone(status?: string): string {
  switch (status) {
    case "live": return "text-mint";
    case "historical": return "text-sky-200";
    case "stale": return "text-amber-200";
    case "completed": return "text-mint";
    case "partial": return "text-amber-200";
    default: return "text-muted";
  }
}

function formatPct(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(2)}%`;
}

export function DailyIntelligencePanel() {
  const [data, setData] = useState<DailyPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const response = await fetch("/api/research/daily", {
        cache: "no-store",
        signal,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(
          payload && typeof payload.detail === "string"
            ? payload.detail
            : `Daily intelligence request failed (${response.status})`,
        );
      }
      setData(payload as DailyPayload);
    } catch (cause) {
      if (cause instanceof Error && cause.name === "AbortError") return;
      setData(null);
      setError(cause instanceof Error ? cause.message : "Daily intelligence unavailable");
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

  const rows = data?.archive?.rows ?? [];
  const latestCycle = data?.status?.latest_cycles?.[0]?.cycle_id ?? "—";
  const quality = rows.find((row) => row.report?.cycle_context?.quality_scorecard)
    ?.report?.cycle_context?.quality_scorecard;
  const providers = rows.find((row) => row.report?.cycle_context?.provider_reliability)
    ?.report?.cycle_context?.provider_reliability?.providers ?? [];
  const cycleStatus = rows.find((row) => row.report?.cycle_context?.status)
    ?.report?.cycle_context?.status;

  return (
    <section
      className="panel space-y-3 rounded-xl border border-iris/20 p-3 sm:p-4"
      aria-label="Daily intelligence research archive"
      style={{ transformStyle: "preserve-3d" }}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="font-mono text-[9px] tracking-[0.18em] text-iris uppercase">
            Daily intelligence · existing worker and skill architecture
          </div>
          <h2 className="mt-1 font-mono text-sm tracking-[0.12em] text-ink uppercase">
            Research reports, quality & archive
          </h2>
          <p className="mt-1 text-[10px] text-muted">
            Read-only archive view. Daily execution remains bounded, scheduled and human-approved.
          </p>
        </div>
        <button
          type="button"
          onClick={() => { void load(); }}
          className="rounded border border-line bg-carbon px-2 py-1 font-mono text-[9px] text-ink"
        >
          Refresh archive
        </button>
      </div>

      <div className="flex flex-wrap gap-x-4 gap-y-1 border-y border-line/50 py-2 font-mono text-[9px] text-muted">
        <span>Cycle: <span className={statusTone(cycleStatus)}>{(cycleStatus ?? "unavailable").toUpperCase()}</span></span>
        <span>Latest: {latestCycle}</span>
        <span>Archived cycles: {data?.status?.archived_cycles ?? 0}</span>
        <span>Reports: {data?.archive?.count ?? 0}</span>
        {loading ? <span>refreshing…</span> : null}
      </div>

      {error ? (
        <div role="status" className="rounded-md border border-amber-400/30 bg-amber-400/[0.05] p-3 font-mono text-[10px] text-amber-100">
          {error}
        </div>
      ) : null}
      {data?.archive_error ? (
        <div role="status" className="rounded-md border border-amber-400/30 bg-amber-400/[0.05] p-3 font-mono text-[10px] text-amber-100">
          Archive unavailable: {data.archive_error}
        </div>
      ) : null}

      <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <Metric label="Observation coverage" value={formatPct(quality?.observation_coverage)} />
        <Metric label="Usable observations" value={String(quality?.usable_observations ?? "—")} />
        <Metric label="Unavailable observations" value={String(quality?.unavailable_observations ?? "—")} />
        <Metric label="Agent participation" value={formatPct(quality?.agent_participation)} />
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Archived market reports</h3>
          <div className="mt-2 max-h-64 space-y-2 overflow-auto">
            {rows.length ? rows.map((row) => (
              <div key={`${row.cycle_id}-${row.market_group}-${row.revision}`} className="border-t border-line/30 pt-2">
                <div className="flex flex-wrap justify-between gap-2 font-mono text-[8px]">
                  <span className="text-iris uppercase">{row.market_group} · revision {row.revision}</span>
                  <span className={statusTone(row.report?.data_status)}>
                    {(row.report?.status_label ?? row.report?.data_status ?? "unavailable").toUpperCase()}
                  </span>
                </div>
                <p className="mt-1 text-[9px] text-muted">
                  {row.report?.headline ?? row.report_error ?? "Report metadata only; no report body stored."}
                </p>
                <div className="mt-1 font-mono text-[8px] text-muted">
                  usable {row.report?.usable_count ?? 0} · unavailable {row.report?.unavailable_count ?? 0} · stale {row.report?.stale_count ?? 0}
                </div>
                <div className="mt-1 truncate font-mono text-[7px] text-muted/70" title={row.content_sha256}>
                  sha256 {row.content_sha256}
                </div>
              </div>
            )) : <p className="font-mono text-[9px] text-muted">DATA UNAVAILABLE · no archived daily report</p>}
          </div>
        </div>

        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Provider reliability observations</h3>
          <div className="mt-2 max-h-64 space-y-1 overflow-auto font-mono text-[9px]">
            {providers.length ? providers.map((row, index) => (
              <div key={`${row.provider}-${index}`} className="flex justify-between gap-2 border-t border-line/30 pt-1">
                <span className="text-ink">{row.provider ?? "unknown"}</span>
                <span className={statusTone(row.health)}>{(row.health ?? "unknown").toUpperCase()}</span>
                <span className="text-muted">{row.observations ?? 0} obs</span>
                <span className="text-muted">{formatPct(row.reliability_score)}</span>
              </div>
            )) : <p className="text-muted">DATA UNAVAILABLE · no in-process provider observations</p>}
          </div>
        </div>
      </div>

      <div className="border-t border-line/50 pt-2 text-[8px] leading-relaxed text-muted">
        {quality?.scorecard_note ?? "Quality metrics describe process coverage, not research correctness."}
        {quality?.data_labels_verified === false ? " Data-label verification failed." : ""}
      </div>
    </section>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-line/60 bg-carbon/40 p-2.5">
      <div className="font-mono text-[8px] tracking-[0.12em] text-muted uppercase">{label}</div>
      <div className="mt-1 font-mono text-[12px] tabular-nums text-ink">{value}</div>
    </div>
  );
}