"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

type Level = [number, number];

type LiquiditySnapshot = {
  symbol: string;
  market_group: string;
  status: string;
  generated_at?: string;
  data_note?: string;
  sources?: { depth?: string | null; trades?: string | null; quote?: string | null };
  quote?: {
    last?: number | null;
    bid?: number | null;
    ask?: number | null;
    status?: string;
    source?: string | null;
    timestamp?: string | null;
    retrieved_at?: string | null;
    change_pct?: number | null;
    volume?: number | null;
    vwap?: number | null;
  } | null;
  depth?: {
    status: string;
    source?: string | null;
    reason?: string;
    retrieved_at?: string | null;
    age_seconds?: number | null;
    bids?: Level[];
    asks?: Level[];
    metrics?: {
      best_bid: number;
      best_ask: number;
      spread: number;
      spread_bps: number;
      bid_depth: number;
      ask_depth: number;
      imbalance: number;
      pressure: string;
      heatmap: Array<{
        price_low: number;
        price_high: number;
        bid_volume: number;
        ask_volume: number;
        total_volume: number;
        level_count: number;
      }>;
      large_orders: Array<{ side: string; price: number; quantity: number }>;
      bid_concentration: { top_5_pct: number };
      ask_concentration: { top_5_pct: number };
    };
  };
  trades?: {
    status: string;
    source?: string | null;
    reason?: string;
    age_seconds?: number | null;
    summary?: {
      trade_count: number;
      volume: number;
      buy_volume: number;
      sell_volume: number;
      delta: number;
      pressure_label: string;
      vwap: number;
      last_price: number;
      first_timestamp: string;
      last_timestamp: string;
    };
    recent?: Array<{
      timestamp: string;
      price: number;
      quantity: number;
      aggressor_side: string;
      source?: string;
    }>;
  };
  research?: {
    agent?: { department: string; method: string; mode: string };
    observations?: Array<{ kind: string; topic: string; statement: string }>;
    predictions?: unknown[];
    recommendations?: unknown[];
  };
};

const ASSETS = [
  { symbol: "BTCUSDT", group: "crypto", label: "BTC / USDT" },
  { symbol: "ETHUSDT", group: "crypto", label: "ETH / USDT" },
  { symbol: "SOLUSDT", group: "crypto", label: "SOL / USDT" },
  { symbol: "AAPL", group: "us", label: "AAPL · US historical" },
  { symbol: "MSFT", group: "us", label: "MSFT · US historical" },
  { symbol: "RELIANCE", group: "india", label: "RELIANCE · India historical" },
  { symbol: "EURUSD", group: "forex", label: "EURUSD · ECB reference" },
  { symbol: "XAUUSD", group: "commodities", label: "Gold · provider gated" },
  { symbol: "XAGUSD", group: "commodities", label: "Silver · provider gated" },
  { symbol: "WTI", group: "commodities", label: "WTI · provider gated" },
  { symbol: "BRENT", group: "commodities", label: "Brent · provider gated" },
];

function formatNumber(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return value.toLocaleString("en-US", { maximumFractionDigits: digits });
}

function statusTone(status?: string): string {
  switch (status) {
    case "live": return "text-mint";
    case "stale": return "text-amber-200";
    case "historical": return "text-sky-200";
    default: return "text-muted";
  }
}

function DepthLadder({ levels, side }: { levels: Level[]; side: "bid" | "ask" }) {
  const max = Math.max(...levels.map(([, quantity]) => quantity), 1);
  return (
    <div className="space-y-1">
      {levels.length ? levels.map(([price, quantity], index) => (
        <div
          key={`${side}-${price}-${index}`}
          className="relative overflow-hidden rounded-sm border border-line/50 bg-carbon/50 px-2 py-1 font-mono text-[9px]"
          style={{ transform: `translateZ(${Math.max(0, 10 - index)}px)` }}
        >
          <div
            className={`absolute inset-y-0 ${side === "bid" ? "left-0 bg-mint/10" : "right-0 bg-rose-400/10"}`}
            style={{ width: `${Math.max(4, (quantity / max) * 100)}%` }}
          />
          <div className="relative flex justify-between gap-2">
            <span className={side === "bid" ? "text-mint" : "text-rose-300"}>{formatNumber(price, 4)}</span>
            <span className="text-ink">{formatNumber(quantity, 6)}</span>
          </div>
        </div>
      )) : <div className="font-mono text-[9px] text-muted">DATA UNAVAILABLE</div>}
    </div>
  );
}

export function LiquidityResearchPanel() {
  const [asset, setAsset] = useState(ASSETS[0]);
  const [data, setData] = useState<LiquiditySnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        symbol: asset.symbol,
        market_group: asset.group,
        interval: "4h",
      });
      const response = await fetch(`/api/liquidity?${params.toString()}`, {
        cache: "no-store",
        signal,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(
          payload && typeof payload.detail === "string"
            ? payload.detail
            : `Liquidity request failed (${response.status})`,
        );
      }
      if (!payload || typeof payload !== "object") {
        throw new Error("Liquidity API returned an invalid payload");
      }
      setData(payload as LiquiditySnapshot);
    } catch (cause) {
      if (cause instanceof Error && cause.name === "AbortError") return;
      setData(null);
      setError(cause instanceof Error ? cause.message : "Liquidity API unavailable");
    } finally {
      setLoading(false);
    }
  }, [asset]);

  useEffect(() => {
    const controller = new AbortController();
    queueMicrotask(() => { void load(controller.signal); });
    const timer = setInterval(() => { void load(); }, 5000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [load]);

  const metrics = data?.depth?.metrics;
  const heatmap = useMemo(() => metrics?.heatmap ?? [], [metrics]);
  const maxHeat = useMemo(
    () => Math.max(...heatmap.map((cell) => cell.total_volume), 1),
    [heatmap],
  );
  const observations = data?.research?.observations ?? [];
  const trades = data?.trades?.recent ?? [];

  return (
    <section
      className="panel space-y-3 rounded-xl border border-iris/20 p-3 sm:p-4"
      aria-label="Liquidity research terminal"
      style={{ transformStyle: "preserve-3d" }}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="font-mono text-[9px] tracking-[0.18em] text-iris uppercase">Liquidity research · verified observations</div>
          <h2 className="mt-1 font-mono text-sm tracking-[0.12em] text-ink uppercase">Real-time depth & trade flow</h2>
          <p className="mt-1 text-[10px] text-muted">
            Provider-attributed observations only. No synthetic liquidity, no trade recommendations.
          </p>
        </div>
        <label className="font-mono text-[9px] text-muted">
          Asset
          <select
            aria-label="Liquidity asset"
            value={`${asset.group}:${asset.symbol}`}
            onChange={(event) => {
              const [group, symbol] = event.target.value.split(":");
              const next = ASSETS.find((item) => item.group === group && item.symbol === symbol);
              if (next) setAsset(next);
            }}
            className="ml-2 rounded border border-line bg-carbon px-2 py-1 text-ink"
          >
            {ASSETS.map((item) => (
              <option key={`${item.group}:${item.symbol}`} value={`${item.group}:${item.symbol}`}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="flex flex-wrap gap-x-4 gap-y-1 border-y border-line/50 py-2 font-mono text-[9px] text-muted">
        <span>Status: <span className={statusTone(data?.status)}>{(data?.status ?? "unavailable").toUpperCase()}</span></span>
        <span>Depth: {data?.depth?.source ?? "unavailable"}</span>
        <span>Trades: {data?.trades?.source ?? "unavailable"}</span>
        <span>Updated: {data?.generated_at ?? "—"}</span>
        {loading ? <span>refreshing…</span> : null}
      </div>

      {error ? (
        <div role="status" className="rounded-md border border-amber-400/30 bg-amber-400/[0.05] p-3 font-mono text-[10px] text-amber-100">
          {error}
        </div>
      ) : null}

      <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <Metric label="Last observation" value={formatNumber(data?.quote?.last, 6)} />
        <Metric label="Spread" value={metrics ? `${formatNumber(metrics.spread, 6)} · ${formatNumber(metrics.spread_bps, 2)} bps` : "—"} />
        <Metric label="Book imbalance" value={metrics ? `${(metrics.imbalance * 100).toFixed(2)}% ${metrics.pressure}` : "—"} />
        <Metric label="Trade delta" value={data?.trades?.summary ? `${formatNumber(data.trades.summary.delta, 4)} ${data.trades.summary.pressure_label}` : "—"} />
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3" style={{ transform: "translateZ(8px)" }}>
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-mint uppercase">Bids · visible depth</h3>
          <div className="mt-2">
            <DepthLadder levels={data?.depth?.bids ?? []} side="bid" />
          </div>
        </div>
        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3" style={{ transform: "translateZ(8px)" }}>
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-rose-300 uppercase">Asks · visible depth</h3>
          <div className="mt-2">
            <DepthLadder levels={data?.depth?.asks ?? []} side="ask" />
          </div>
        </div>
      </div>

      <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
        <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Liquidity heatmap · actual levels</h3>
        {heatmap.length ? (
          <div className="mt-2 grid grid-cols-2 gap-1 sm:grid-cols-3 md:grid-cols-4">
            {heatmap.map((cell, index) => {
              const intensity = Math.max(0.08, cell.total_volume / maxHeat);
              const bidShare = cell.total_volume ? cell.bid_volume / cell.total_volume : 0;
              return (
                <div
                  key={`${cell.price_low}-${cell.price_high}-${index}`}
                  className="rounded border border-line/50 p-2 font-mono text-[8px]"
                  style={{
                    background: bidShare >= 0.5
                      ? `rgba(87,224,160,${intensity * 0.28})`
                      : `rgba(253,127,149,${intensity * 0.28})`,
                    transform: `translateZ(${Math.round(intensity * 12)}px)`,
                  }}
                  title={`Bid ${formatNumber(cell.bid_volume, 6)} · Ask ${formatNumber(cell.ask_volume, 6)}`}
                >
                  <div className="text-ink">{formatNumber(cell.price_low, 4)}–{formatNumber(cell.price_high, 4)}</div>
                  <div className="text-muted">{formatNumber(cell.total_volume, 4)} · {cell.level_count} levels</div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="mt-2 font-mono text-[9px] text-muted">DATA UNAVAILABLE · no verified depth levels</p>
        )}
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Recent exchange trades</h3>
          <div className="mt-2 max-h-48 space-y-1 overflow-auto font-mono text-[9px]">
            {trades.length ? trades.slice(-12).reverse().map((trade, index) => (
              <div key={`${trade.timestamp}-${index}`} className="flex justify-between gap-2 border-t border-line/30 pt-1">
                <span className="text-muted">{trade.timestamp}</span>
                <span className="text-ink">{formatNumber(trade.price, 4)}</span>
                <span className="text-muted">{formatNumber(trade.quantity, 6)}</span>
                <span className={trade.aggressor_side === "buy" ? "text-mint" : "text-rose-300"}>
                  {trade.aggressor_side.toUpperCase()}
                </span>
              </div>
            )) : <p className="text-muted">DATA UNAVAILABLE</p>}
          </div>
        </div>
        <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
          <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Agent observations</h3>
          <div className="mt-2 max-h-48 space-y-2 overflow-auto">
            {observations.length ? observations.map((item, index) => (
              <div key={`${item.topic}-${index}`} className="border-t border-line/30 pt-2">
                <div className="font-mono text-[8px] tracking-[0.12em] text-iris uppercase">
                  {item.kind} · {item.topic.replaceAll("_", " ")}
                </div>
                <p className="mt-1 text-[9px] leading-relaxed text-muted">{item.statement}</p>
              </div>
            )) : <p className="font-mono text-[9px] text-muted">DATA UNAVAILABLE</p>}
          </div>
        </div>
      </div>

      <div className="border-t border-line/50 pt-2 text-[8px] leading-relaxed text-muted">
        {data?.data_note ?? "No liquidity observation loaded."} Observations only; no predictions, recommendations or execution.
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
