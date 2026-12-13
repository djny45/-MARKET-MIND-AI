"use client";

import { useEffect, useMemo, useState } from "react";
import type { ResearchBarsResult } from "@/lib/researchBars";
import { candleDirection, chartDomain, formatChartPrice, windowChangePct, type ChartBar } from "@/lib/priceChartMath";

const SYMBOLS = ["BTCUSD", "ETHUSD", "SOLUSD", "BNBUSD"] as const;
const INTERVALS = ["15m", "1h", "4h", "1d"] as const;
type SymbolKey = (typeof SYMBOLS)[number];
type IntervalKey = (typeof INTERVALS)[number];

const UP = "#4ade80";
const DOWN = "#f87171";
const FLAT = "#a3a3a3";

export function PriceChartPanel({ initial }: { initial: ResearchBarsResult | null }) {
  const [symbol, setSymbol] = useState<SymbolKey>("BTCUSD");
  const [interval, setInterval] = useState<IntervalKey>("4h");
  const [fetched, setFetched] = useState<ResearchBarsResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Seed from the shell's already-fetched 4h bars when selection matches.
  const initialBars = useMemo<ChartBar[]>(() => {
    if (!initial?.available || symbol !== "BTCUSD" || interval !== "4h") return [];
    return initial.bars.filter((b) => b.symbol === symbol);
  }, [initial, symbol, interval]);

  useEffect(() => {
    if (symbol === "BTCUSD" && interval === "4h" && initial?.available) return;
    let cancelled = false;
    const controller = new AbortController();
    const load = async () => {
      try {
        const response = await fetch(`/api/research-bars?symbols=${symbol}&interval=${interval}`, {
          signal: controller.signal,
          cache: "no-store",
        });
        const payload = await response.json().catch(() => null);
        if (!response.ok) throw new Error(typeof payload?.detail === "string" ? payload.detail : `HTTP ${response.status}`);
        const primaryBars = (payload as ResearchBarsResult | null)?.available
          ? (payload as ResearchBarsResult).bars.filter((b) => b.symbol === symbol)
          : [];
        if (primaryBars.length) {
          if (!cancelled) {
            setFetched(payload as ResearchBarsResult);
            setError(null);
          }
          return;
        }
        // D1 history store unavailable/empty: fall back to keyless direct
        // provider klines (server route, labelled binance-public-direct).
        const direct = await fetch(`/api/direct-bars?symbols=${symbol}&interval=${interval}`, {
          signal: controller.signal,
          cache: "no-store",
        });
        const directPayload = await direct.json().catch(() => null);
        if (!cancelled) {
          if (directPayload?.available && Array.isArray(directPayload.bars) && directPayload.bars.length) {
            setFetched(directPayload as ResearchBarsResult);
            setError(null);
          } else {
            setFetched(payload as ResearchBarsResult);
            setError(null);
          }
        }
      } catch (cause) {
        if (!cancelled && (cause as Error).name !== "AbortError") {
          setFetched(null);
          setError(cause instanceof Error ? cause.message : "Price history unavailable");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void load();
    return () => { cancelled = true; controller.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbol, interval]);

  const result = fetched ?? (initialBars.length ? initial : null);
  const bars = useMemo<ChartBar[]>(() => {
    if (!result?.available) return [];
    return result.bars.filter((b) => b.symbol === symbol);
  }, [result, symbol]);

  const domain = useMemo(() => chartDomain(bars), [bars]);
  const changePct = useMemo(() => windowChangePct(bars), [bars]);
  const last = bars[bars.length - 1] ?? null;
  const source = bars[0]?.source ?? null;
  const latestEvent = last?.timestamp ?? null;

  const W = 720;
  const H = 260;
  const PAD_X = 8;
  const PAD_Y = 12;
  const slot = bars.length ? (W - PAD_X * 2) / bars.length : 0;
  const y = (value: number) => (domain ? PAD_Y + ((domain.max - value) / (domain.max - domain.min)) * (H - PAD_Y * 2) : 0);

  return (
    <section aria-label="Price chart" className="panel overflow-hidden rounded-xl">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/70 px-3 py-2.5 sm:px-4">
        <div className="flex items-center gap-2">
          <h2 className="font-mono text-[11px] font-semibold tracking-[0.14em] text-ink uppercase">Price chart</h2>
          <label className="sr-only" htmlFor="chart-symbol">Symbol</label>
          <select
            id="chart-symbol"
            value={symbol}
            onChange={(e) => { setSymbol(e.target.value as SymbolKey); setFetched(null); setLoading(true); }}
            className="rounded-sm border border-line bg-carbon px-1.5 py-1 font-mono text-[10px] text-ink uppercase outline-none focus:border-iris"
          >
            {SYMBOLS.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <label className="sr-only" htmlFor="chart-interval">Interval</label>
          <select
            id="chart-interval"
            value={interval}
            onChange={(e) => { setInterval(e.target.value as IntervalKey); setFetched(null); setLoading(true); }}
            className="rounded-sm border border-line bg-carbon px-1.5 py-1 font-mono text-[10px] text-ink uppercase outline-none focus:border-iris"
          >
            {INTERVALS.map((i) => <option key={i} value={i}>{i}</option>)}
          </select>
        </div>
        {last ? (
          <div className="text-right">
            <span className="font-mono text-base font-semibold tabular-nums text-ink">
              {formatChartPrice(last.close)} <span className="text-[10px] text-muted">USDT</span>
            </span>{" "}
            {changePct !== null ? (
              <span className="font-mono text-[11px] tabular-nums" style={{ color: changePct >= 0 ? UP : DOWN }}>
                {changePct >= 0 ? "+" : ""}{changePct.toFixed(2)}%
              </span>
            ) : null}
          </div>
        ) : null}
      </div>

      <div className="px-3 py-2 sm:px-4">
        {bars.length && domain ? (
          <>
            <svg
              viewBox={`0 0 ${W} ${H}`}
              className="h-64 w-full"
              role="img"
              aria-label={`${symbol} ${interval} candlestick chart, ${bars.length} bars, last close ${formatChartPrice(last!.close)} USDT at ${latestEvent}, source ${source ?? "unavailable"}`}
              preserveAspectRatio="none"
            >
              {bars.map((bar, idx) => {
                const x = PAD_X + idx * slot + slot / 2;
                const dir = candleDirection(bar);
                const color = dir === "up" ? UP : dir === "down" ? DOWN : FLAT;
                const bodyTop = y(Math.max(bar.open, bar.close));
                const bodyBottom = y(Math.min(bar.open, bar.close));
                const bodyW = Math.max(1, Math.min(slot * 0.62, 14));
                return (
                  <g key={`${bar.timestamp}-${idx}`}>
                    <line x1={x} x2={x} y1={y(bar.high)} y2={y(bar.low)} stroke={color} strokeWidth="1" />
                    <rect x={x - bodyW / 2} y={bodyTop} width={bodyW} height={Math.max(1, bodyBottom - bodyTop)} fill={color} />
                  </g>
                );
              })}
              <line
                x1={PAD_X}
                x2={W - PAD_X}
                y1={y(last!.close)}
                y2={y(last!.close)}
                stroke="#f5a400"
                strokeWidth="1"
                strokeDasharray="4 3"
                opacity="0.7"
              />
            </svg>
            <p className="mt-1 font-mono text-[8.5px] tracking-[0.1em] text-muted uppercase">
              {symbol} · {interval} · {bars.length} bars · source {source ?? "unavailable"} · last {latestEvent ? new Date(latestEvent).toISOString().slice(0, 16).replace("T", " ") + " UTC" : "—"} · historical research data
            </p>
          </>
        ) : (
          <div className="flex h-64 items-center justify-center rounded-sm border border-line/60 bg-carbon/40 px-4 text-center" role="status">
            <p className="font-mono text-[10px] tracking-[0.12em] text-muted uppercase">
              {loading ? "Loading provider bars…" : error ? `Price history unavailable: ${error}` : "No verified bars for this symbol and interval"}
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
