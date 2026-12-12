"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { ResearchBarsResult } from "@/lib/researchBars";

type StructureEvent = {
  type: string;
  direction: string;
  bar_index: number;
  level: number;
  confirmed_at: number;
};

type Swing = {
  kind: string;
  index: number;
  confirmed_at: number;
  level: number;
};

type Gap = {
  type: string;
  direction: string;
  bar_index: number;
  created_at: number;
  top: number;
  bottom: number;
};

type Analysis = {
  method: string;
  swing_length: number;
  swings: Swing[];
  events: StructureEvent[];
  fair_value_gaps: Gap[];
  latest_confirmed_trend: string;
  lookahead_policy: string;
  research_only: boolean;
  broker_execution: boolean;
  limitations: string[];
};

const SYMBOLS = ["BTCUSD", "ETHUSD", "SOLUSD", "BNBUSD"];

export function MarketStructureResearchPanel({ data }: { data: ResearchBarsResult }) {
  const [symbol, setSymbol] = useState(SYMBOLS[0]);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [operatorToken, setOperatorToken] = useState(() => {
    if (typeof window === "undefined") return "";
    try {
      return window.sessionStorage.getItem("mm-terminal-operator-token") ?? "";
    } catch {
      // Storage can be unavailable in hardened browser contexts.
      return "";
    }
  });
  // Typing edits a draft only; the stored/committed token changes on blur so
  // partial keystrokes never reach sessionStorage or the proxy header.
  const [operatorTokenDraft, setOperatorTokenDraft] = useState(operatorToken);

  const bars = useMemo(
    () => data.bars.filter((bar) => bar.symbol === symbol).sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp)),
    [data.bars, symbol],
  );

  const run = useCallback(async (signal?: AbortSignal) => {
    setAnalysis(null);
    setError(null);
    if (!data.enabled || !data.available) {
      setError(data.detail || "Historical research data is unavailable. Configure the backend history API and provider ingestion first.");
      return;
    }
    if (bars.length < 3) {
      setError(`At least 3 valid OHLC candles are required for ${symbol}; received ${bars.length}.`);
      return;
    }
    setBusy(true);
    try {
      const headers: Record<string, string> = { "content-type": "application/json" };
      if (operatorToken.trim()) headers["x-terminal-operator-token"] = operatorToken.trim();
      const response = await fetch("/api/research/market-structure", {
        method: "POST",
        cache: "no-store",
        signal,
        headers,
        body: JSON.stringify({
          high: bars.map((bar) => bar.high),
          low: bars.map((bar) => bar.low),
          close: bars.map((bar) => bar.close),
          swing_length: 3,
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof payload?.detail === "string" ? payload.detail : `Analysis unavailable (${response.status})`);
      setAnalysis(payload as Analysis);
    } catch (cause) {
      if (cause instanceof Error && cause.name === "AbortError") return;
      setError(cause instanceof Error ? cause.message : "Market structure analysis unavailable.");
    } finally {
      setBusy(false);
    }
  }, [bars, data.enabled, data.available, data.detail, symbol, operatorToken]);

  useEffect(() => {
    const controller = new AbortController();
    queueMicrotask(() => { void run(controller.signal); });
    return () => controller.abort();
  }, [run]);

  const latest = bars[bars.length - 1];
  const volumeUnavailable = bars.some((bar) => bar.source === "coingecko-public");
  const provenance = [...new Set(bars.map((bar) => bar.source))].join(", ") || "unavailable";
  const status = [...new Set(bars.map((bar) => bar.status))].join(", ") || "unavailable";

  return (
    <section className="panel space-y-3 rounded-xl border border-iris/20 p-3 sm:p-4" aria-label="Market Lab market structure research">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="font-mono text-[9px] tracking-[0.18em] text-iris uppercase">Market Lab · calculation module</div>
          <h2 className="mt-1 font-mono text-sm tracking-[0.12em] text-ink uppercase">Market structure research</h2>
          <p className="mt-1 text-[10px] text-muted">Confirmed swings · BOS / CHoCH · three-bar fair-value gaps</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="font-mono text-[9px] text-muted">
            Instrument
            <select
              aria-label="Market structure instrument"
              value={symbol}
              onChange={(event) => setSymbol(event.target.value)}
              className="ml-2 rounded border border-line bg-carbon px-2 py-1 text-ink"
            >
              {SYMBOLS.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
          <label className="font-mono text-[9px] text-muted">
            Operator token
            <input
              aria-label="Terminal operator token"
              type="password"
              autoComplete="off"
              value={operatorTokenDraft}
              onChange={(event) => setOperatorTokenDraft(event.target.value)}
              onBlur={() => {
                const value = operatorTokenDraft.trim();
                setOperatorToken(value);
                setOperatorTokenDraft(value);
                try {
                  window.sessionStorage.setItem("mm-terminal-operator-token", value);
                } catch {
                  // Keep the in-memory value when storage is unavailable.
                }
              }}
              placeholder="required for secured proxy"
              className="ml-2 w-40 rounded border border-line bg-carbon px-2 py-1 text-ink"
            />
          </label>
        </div>
      </div>

      <div className="flex flex-wrap gap-x-4 gap-y-1 border-y border-line/50 py-2 font-mono text-[9px] text-muted">
        <span>{bars.length} OHLC bars</span>
        <span>Interval: {bars[0]?.interval ?? "—"}</span>
        <span>Source: {provenance}</span>
        <span>Status: {status}</span>
        <span>Latest: {latest?.timestamp ?? "—"}</span>
      </div>

      {data.stale ? <div role="status" className="text-[9px] font-mono text-amber-200">STALE INPUT — interpret findings cautiously.</div> : null}
      {error ? (
        <div role="status" className="rounded-md border border-amber-400/30 bg-amber-400/[0.05] p-3 font-mono text-[10px] text-amber-100">
          {error}
        </div>
      ) : null}
      {busy ? <div className="font-mono text-[10px] text-muted">Calculating from stored OHLC bars…</div> : null}

      {analysis ? (
        <>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
            <Metric label="Trend" value={analysis.latest_confirmed_trend.toUpperCase()} />
            <Metric label="Confirmed swings" value={String(analysis.swings.length)} />
            <Metric label="BOS / CHoCH" value={String(analysis.events.length)} />
            <Metric label="Fair-value gaps" value={String(analysis.fair_value_gaps.length)} />
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
              <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Latest structure events</h3>
              {analysis.events.length ? (
                <div className="mt-2 space-y-2">
                  {analysis.events.slice(-5).reverse().map((item, index) => (
                    <div key={`${item.bar_index}-${index}`} className="flex justify-between gap-2 border-t border-line/40 pt-2 font-mono text-[9px]">
                      <span className="text-ink">{item.type} · {item.direction}</span>
                      <span className="text-muted">bar {item.bar_index} · {item.level}</span>
                    </div>
                  ))}
                </div>
              ) : <p className="mt-2 text-[9px] text-muted">No confirmed break events in this sample.</p>}
            </div>
            <div className="rounded-lg border border-line/60 bg-carbon/40 p-3">
              <h3 className="font-mono text-[9px] tracking-[0.14em] text-ink uppercase">Latest fair-value gaps</h3>
              {analysis.fair_value_gaps.length ? (
                <div className="mt-2 space-y-2">
                  {analysis.fair_value_gaps.slice(-5).reverse().map((item, index) => (
                    <div key={`${item.created_at}-${index}`} className="flex justify-between gap-2 border-t border-line/40 pt-2 font-mono text-[9px]">
                      <span className="text-ink">{item.direction}</span>
                      <span className="text-muted">bar {item.created_at} · {item.bottom}–{item.top}</span>
                    </div>
                  ))}
                </div>
              ) : <p className="mt-2 text-[9px] text-muted">No three-bar gaps detected in this sample.</p>}
            </div>
          </div>
          <p className="text-[8px] leading-relaxed text-muted">
            Look-ahead policy: {analysis.lookahead_policy}. Swings appear only after right-side confirmation. Events are descriptive, not forecasts.
          </p>
        </>
      ) : null}
      <div className="border-t border-line/50 pt-2 text-[8px] leading-relaxed text-muted">
        Historical research only · broker execution disabled · no trade recommendations. Every candle retains its provider, event timestamp and retrieval timestamp; historical bars are not live quotes.{volumeUnavailable ? " CoinGecko OHLC does not provide volume; volume=0 marks a missing field, not zero trading." : ""}
        {analysis?.limitations?.length ? ` ${analysis.limitations.join(" ")}` : ""}
      </div>
    </section>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-line/60 bg-carbon/40 p-2.5">
      <div className="font-mono text-[8px] tracking-[0.12em] text-muted uppercase">{label}</div>
      <div className="mt-1 font-mono text-[13px] tabular-nums text-ink">{value}</div>
    </div>
  );
}
