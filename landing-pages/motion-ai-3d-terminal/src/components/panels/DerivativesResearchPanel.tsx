"use client";

import { useCallback, useEffect, useState } from "react";

type QualityRow = {
  component: string;
  available: boolean;
  source?: string | null;
  status: string;
  event_time?: string | null;
  retrieved_at?: string | null;
  observation_type?: string;
  reason?: string | null;
};

type DerivativesSnapshot = {
  symbol: string;
  status: string;
  status_label?: string;
  generated_at?: string;
  data_note?: string;
  funding?: {
    available: boolean;
    status: string;
    source?: string | null;
    funding_rate?: number | null;
    funding_time?: string | null;
    open_interest_usd?: number | null;
    open_interest_time?: string | null;
    reason?: string | null;
  };
  funding_history?: {
    available: boolean;
    status: string;
    source?: string | null;
    observations?: Array<{
      symbol: string;
      funding_rate: number;
      funding_time: string;
      method?: string | null;
    }>;
    count?: number;
  };
  liquidations?: {
    available: boolean;
    status: string;
    source?: string | null;
    events?: Array<{
      symbol: string;
      side?: string | null;
      price: number;
      size: number;
      notional: number;
      event_time: string;
    }>;
    count?: number;
    derived_summary?: {
      observation_type?: string;
      total_notional?: number | null;
      by_side?: Record<string, { count: number; notional: number }>;
    };
  };
  hyperliquid?: {
    available: boolean;
    status: string;
    source?: string | null;
    symbol?: string | null;
    funding_rate?: number | null;
    open_interest_base?: number | null;
    open_interest_usd?: number | null;
    mark_price?: number | null;
    event_time?: string | null;
    retrieved_at?: string | null;
    reason?: string | null;
    derived_fields?: string[];
  };
  quality?: QualityRow[];
  data_classes?: {
    observed?: string[];
    derived?: string[];
    unavailable?: string[];
  };
};

const ASSETS = [
  { symbol: "BTC-USDT-SWAP", label: "BTC perpetual" },
  { symbol: "ETH-USDT-SWAP", label: "ETH perpetual" },
  { symbol: "SOL-USDT-SWAP", label: "SOL perpetual" },
];

function formatNumber(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return value.toLocaleString("en-US", { maximumFractionDigits: digits });
}

function formatFunding(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(6)}%`;
}

function statusTone(status?: string): string {
  switch (status) {
    case "live": return "text-mint";
    case "historical": return "text-sky-200";
    case "stale": return "text-amber-200";
    default: return "text-muted";
  }
}

export function DerivativesResearchPanel() {
  const [symbol, setSymbol] = useState(ASSETS[0].symbol);
  const [data, setData] = useState<DerivativesSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ symbol });
      const response = await fetch(`/api/research/derivatives?${params}`, {
        cache: "no-store",
        signal,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(
          payload && typeof payload.detail === "string"
            ? payload.detail
            : `Derivatives request failed (${response.status})`,
        );
      }
      if (!payload || typeof payload !== "object") {
        throw new Error("Derivatives API returned an invalid payload");
      }
      setData(payload as DerivativesSnapshot);
    } catch (cause) {
      if (cause instanceof Error && cause.name === "AbortError") return;
      setData(null);
      setError(cause instanceof Error ? cause.message : "Derivatives API unavailable");
    } finally {
      setLoading(false);
    }
  }, [symbol]);

  useEffect(() => {
    const controller = new AbortController();
    queueMicrotask(() => { void load(controller.signal); });
    const timer = setInterval(() => { void load(); }, 30_000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [load]);

  const history = data?.funding_history?.observations ?? [];
  const liquidations = data?.liquidations?.events ?? [];
  const quality = data?.quality ?? [];

  return (
    <section
      className="panel space-y-3 rounded-xl border border-iris/20 p-3 sm:p-4"
      aria-label="Derivatives funding open interest and liquidation research"
      style={{ transformStyle: "preserve-3d" }}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="font-mono text-[9px] tracking-[0.18em] text-iris uppercase">
            Derivatives research · public REST observations
          </div>
          <h2 className="mt-1 font-mono text-sm tracking-[0.12em] text-ink uppercase">
            Funding, open interest & liquidations
          </h2>
          <p className="mt-1 text-[10px] text-muted">
            Provider-reported snapshots with derived fields labelled separately. Not a live stream.
          </p>
        </div>
        <label className="font-mono text-[9px] text-muted">
          Instrument
          <select
            aria-label="Derivatives instrument"
            value={symbol}
            onChange={(event) => setSymbol(event.target.value)}
            className="ml-2 rounded border border-line bg-carbon px-2 py-1 text-ink"
          >
            {ASSETS.map((asset) => (
              <option key={asset.symbol} value={asset.symbol}>{asset.label}</option>
            ))}
          </select>
        </label>
      </div>

      <div className="flex flex-wrap gap-x-4 gap-y-1 border-y border-line/50 py-2 font-mono text-[9px] text-muted">
        <span>Status: <span className={statusTone(data?.status)}>{(data?.status ?? "unavailable").toUpperCase()}</span></span>
        <span>Funding: {data?.funding?.source ?? "unavailable"}</span>
        <span>Liquidations: {data?.liquidations?.source ?? "unavailable"}</span>
        <span>Updated: {data?.generated_at ?? "—"}</span>
        {loading ? <span>refreshing…</span> : null}
      </div>

      {error ? (
        <div role="status" className="rounded-md border border-amber-400/30 bg-amber-400/[0.05] p-3 font-mono text-[10px] text-amber-100">
          {error}
        </div>
      ) : null}

      <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <Metric label="OKX funding" value={formatFunding(data?.funding?.funding_rate)} />
        <Metric label="OKX open interest" value={formatNumber(data?.funding?.open_interest_usd, 2)} />
        <Metric label="Liquidation notional (derived)" value={formatNumber(data?.liquidations?.derived_summary?.total_notional, 2)} />
        <Metric label="Hyperliquid OI USD (derived)" value={formatNumber(data?.hyperliquid?.open_interest_usd, 2)} />
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Funding history · provider reported</h3>
          <div className="mt-2 max-h-48 space-y-1 overflow-auto font-mono text-[9px]">
            {history.length ? history.slice(0, 20).map((row, index) => (
              <div key={`${row.funding_time}-${index}`} className="flex justify-between gap-2 border-t border-line/30 pt-1">
                <span className="text-muted">{row.funding_time}</span>
                <span className="text-ink">{formatFunding(row.funding_rate)}</span>
                <span className="text-muted">{row.method ?? "—"}</span>
              </div>
            )) : <p className="text-muted">DATA UNAVAILABLE</p>}
          </div>
        </div>

        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Filled liquidations · provider reported</h3>
          <div className="mt-2 max-h-48 space-y-1 overflow-auto font-mono text-[9px]">
            {liquidations.length ? liquidations.slice(0, 20).map((event, index) => (
              <div key={`${event.event_time}-${index}`} className="grid grid-cols-4 gap-2 border-t border-line/30 pt-1">
                <span className="text-muted">{event.event_time}</span>
                <span className="text-ink">{formatNumber(event.price, 4)}</span>
                <span className="text-muted">{formatNumber(event.size, 6)}</span>
                <span className={event.side === "long" ? "text-rose-300" : "text-mint"}>
                  {(event.side ?? "unknown").toUpperCase()}
                </span>
              </div>
            )) : <p className="text-muted">DATA UNAVAILABLE · no verified liquidation events</p>}
          </div>
        </div>
      </div>

      <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
        <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Source quality & freshness</h3>
        <div className="mt-2 grid grid-cols-1 gap-1 md:grid-cols-2">
          {quality.length ? quality.map((row, index) => (
            <div key={`${row.component}-${index}`} className="rounded border border-line/40 px-2 py-1 font-mono text-[8px]">
              <div className="flex justify-between gap-2">
                <span className="text-ink">{row.component.replaceAll("_", " ")}</span>
                <span className={statusTone(row.status)}>{row.status.toUpperCase()}</span>
              </div>
              <div className="text-muted">{row.source ?? "unavailable"} · {row.observation_type ?? "provider_reported"}</div>
              <div className="text-muted">event {row.event_time ?? "—"} · retrieved {row.retrieved_at ?? "—"}</div>
            </div>
          )) : <p className="font-mono text-[9px] text-muted">DATA UNAVAILABLE</p>}
        </div>
      </div>

      <div className="border-t border-line/50 pt-2 text-[8px] leading-relaxed text-muted">
        {data?.data_note ?? "No derivatives observation loaded."}
        {data?.data_classes?.derived?.length ? ` Derived: ${data.data_classes.derived.join(", ")}.` : ""}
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