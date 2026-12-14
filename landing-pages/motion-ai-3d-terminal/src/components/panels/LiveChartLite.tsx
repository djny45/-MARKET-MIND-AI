"use client";

import { useEffect, useMemo, useRef } from "react";
import type { IChartApi, ISeriesApi, CandlestickData, UTCTimestamp } from "lightweight-charts";
import { useBars } from "@/lib/api/hooks";
import type { NormalizedBar } from "@/lib/api/types";

/** TradingView Lightweight Charts panel using the normalized data layer. */
export function LiveChartLite({ symbol = "BTCUSD", interval = "4h" }: { symbol?: string; interval?: string }) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const query = useBars(symbol, interval);
  const bars = useMemo(() => query.data?.data ?? [], [query.data]);

  useEffect(() => {
    let disposed = false;
    const host = hostRef.current;
    if (!host) return;
    // Dynamic import avoids any SSR window/DOM access during Vercel builds.
    void import("lightweight-charts").then(({ createChart, CandlestickSeries }) => {
      if (disposed || !hostRef.current) return;
      const chart = createChart(hostRef.current, {
        layout: { background: { color: "#0a0d12" }, textColor: "#94a3b8" },
        grid: { vertLines: { color: "#171d28" }, horzLines: { color: "#171d28" } },
        rightPriceScale: { borderColor: "#171d28" },
        timeScale: { borderColor: "#171d28", timeVisible: true },
        width: hostRef.current.clientWidth || 720,
        height: 320,
      });
      const series = chart.addSeries(CandlestickSeries, {
        upColor: "#10b981", downColor: "#ef4444",
        borderUpColor: "#10b981", borderDownColor: "#ef4444",
        wickUpColor: "#10b981", wickDownColor: "#ef4444",
      });
      chartRef.current = chart;
      seriesRef.current = series;
      const observer = new ResizeObserver(() => {
        if (hostRef.current && chartRef.current) {
          chartRef.current.applyOptions({ width: hostRef.current.clientWidth });
        }
      });
      observer.observe(hostRef.current);
      return () => observer.disconnect();
    });
    return () => {
      disposed = true;
      chartRef.current?.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, []);

  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    const data: CandlestickData<UTCTimestamp>[] = bars.map((bar: NormalizedBar) => ({
      time: bar.time as UTCTimestamp,
      open: bar.open, high: bar.high, low: bar.low, close: bar.close,
    }));
    if (data.length) {
      series.setData(data);
      chartRef.current?.timeScale().fitContent();
    } else {
      series.setData([]);
    }
  }, [bars]);

  const state = query.data?.state ?? "loading";
  return (
    <section className="inst-panel" aria-label={`Live chart ${symbol} ${interval}`}>
      <div className="inst-head">
        <span className="inst-title mono">{symbol} · {interval} · LIVE CHART</span>
        <span className="mono text-[8.5px] text-muted uppercase">{state} · {bars.length} bars</span>
      </div>
      <div ref={hostRef} style={{ width: "100%", minHeight: 320 }} />
      {state !== "ready" || bars.length === 0 ? (
        <p className="m-0 px-3 pb-3 font-mono text-[10px] text-muted">
          {state === "loading" ? "Loading verified bars…" : state === "error" ? `Chart data error: ${query.data?.detail ?? "unknown"}` : "No verified bars for this symbol/interval."}
        </p>
      ) : null}
    </section>
  );
}
