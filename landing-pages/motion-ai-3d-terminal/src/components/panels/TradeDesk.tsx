"use client";

/**
 * Trade Desk — what the desk's AI agents currently read, and the hypothetical
 * scenario each would imply on the selected instrument.
 *
 * Everything here is computed from VERIFIED historical bars (via the public
 * research-bars feed) and derived from the same deterministic strategy
 * mapping the supervisor league uses. Recommendations are HYPOTHETICAL
 * research scenarios, explicitly NOT routed orders: this terminal has no
 * execution path, and nothing here places, routes or executes anything.
 */
import { useMemo } from "react";
import { useBars, useMicrostructure } from "@/lib/api/hooks";
import { computeLiquidityFromBook } from "@/lib/liquidity";
import type { FiveMarketQuote } from "@/lib/quoteState";
import {
  computeSignals,
  strategyForAgent,
  strategyLabel,
  workerNumericId,
  type BacktestBar,
} from "@/lib/backtest";
import { listTemplateWorkers } from "@/lib/agentRegistry";
import type { AgentView } from "@/lib/types";

const UP = "#089981";
const DOWN = "#F23645";
const AMBER = "#f5a400";

function toBacktestBars(bars: Array<{ time: number; open: number; high: number; low: number; close: number; volume: number }> | undefined): BacktestBar[] {
  if (!bars) return [];
  return bars
    .filter((b) => b.close > 0 && b.high > 0 && b.low > 0)
    .map((b) => ({
      timestamp: new Date(b.time * 1000).toISOString(),
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
      volume: b.volume,
    }));
}

function atr(bars: BacktestBar[], period = 14): number {
  if (bars.length <= period) return 0;
  let sum = 0;
  for (let i = bars.length - period; i < bars.length - 1; i += 1) {
    const prevClose = bars[i]!.close;
    const high = bars[i + 1]!.high;
    const low = bars[i + 1]!.low;
    const tr = Math.max(high - low, Math.abs(high - prevClose), Math.abs(low - prevClose));
    sum += tr;
  }
  return sum / period;
}

type AgentRead = {
  agent: AgentView;
  strategy: string;
  stance: "bullish" | "bearish" | "flat";
  entry: number;
  stop: number;
  target: number;
  atr: number;
};

export function TradeDesk({
  quotes,
  selectedSymbol,
  agents,
}: {
  quotes: FiveMarketQuote[];
  selectedSymbol: string;
  agents: AgentView[] | null;
}) {
  const symbol = selectedSymbol || "BTCUSD";
  const quote = quotes.find((item) => item.symbol === symbol) ?? null;
  const query = useBars(symbol, "4h");
  const bookFeed = useMicrostructure(symbol);
  const liquidity = useMemo(() => computeLiquidityFromBook(bookFeed.data?.data), [bookFeed.data]);
  const bars = useMemo(() => toBacktestBars(query.data?.data), [query.data]);

  const reads = useMemo<AgentRead[] | null>(() => {
    if (bars.length < 60) return null;
    const rows: AgentRead[] = [];
    for (const agent of agents ?? []) {
      const numericId = agent.id;
      const params = strategyForAgent(agent, numericId);
      const signals = computeSignals(bars, params, liquidity);
      const stanceSignal = signals[signals.length - 1] ?? 0;
      const stance = stanceSignal > 0 ? "bullish" : stanceSignal < 0 ? "bearish" : "flat";
      const close = bars[bars.length - 1]!.close;
      const atrValue = atr(bars);
      rows.push({
        agent,
        strategy: strategyLabel(params),
        stance,
        entry: close,
        stop: stanceSignal < 0 ? close + 1.5 * atrValue : close - 1.5 * atrValue,
        target: stanceSignal > 0 ? close + 3 * atrValue : close - 3 * atrValue,
        atr: atrValue,
      });
    }
    return rows.sort((a, b) => (b.agent.signalsCount ?? 0) - (a.agent.signalsCount ?? 0));
  }, [agents, bars, liquidity]);

  const refresh = query.data?.updatedAt ?? null;

  return (
    <section className="inst-panel" aria-label="Trade desk" data-testid="trade-desk">
      <div className="inst-head">
        <span className="inst-title mono">Trade Desk · Agent Reads</span>
        <span className="mono text-[8.5px] tracking-[0.14em] text-muted uppercase">
          {quote ? `${quote.last?.toLocaleString(undefined, { maximumFractionDigits: 2 }) ?? "—"} · ${quote.source ?? "unknown"} · verified` : "no verified quote"}
        </span>
      </div>
      <div className="inst-body">
        {quote === null || quote.status === "UNAVAILABLE" || quote.last === null ? (
          <p className="m-0 font-mono text-[10px] text-muted">No verified quote for {symbol} — no reads published rather than estimated.</p>
        ) : bars.length < 60 ? (
          <p className="m-0 font-mono text-[10px] text-muted">
            Not enough verified {symbol} 4h bars for the desk ({query.data?.state ?? "loading"} · {query.data?.detail ?? ""}). Nothing read rather than fabricated.
          </p>
        ) : reads === null ? (
          <p className="m-0 font-mono text-[10px] text-muted">Agent reads are still deriving from verified bars.</p>
        ) : (
          <>
            <div className="grid gap-1">
              {reads.slice(0, 8).map((read) => {
                const stanceColor = read.stance === "bullish" ? UP : read.stance === "bearish" ? DOWN : "var(--muted)";
                return (
                  <div key={read.agent.id} className="rounded-sm border border-line/50 px-2 py-1" style={{ borderLeftColor: stanceColor }}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[9px] text-muted">{read.agent.callsign} · {read.agent.codename}</span>
                      <span className="font-mono text-[9px] uppercase" style={{ color: stanceColor }}>{read.stance} · {read.strategy}</span>
                    </div>
                    <div className="mt-0.5 flex items-center justify-between gap-2 font-mono text-[10px] tabular-nums">
                      <span className="text-muted">entry {read.entry.toFixed(2)}</span>
                      <span style={{ color: UP }}>target {read.target.toFixed(2)}</span>
                      <span style={{ color: DOWN }}>stop {read.stop.toFixed(2)}</span>
                    </div>
                    <div className="mt-0.5 font-mono text-[8.5px] text-muted/80">
                      ATR(14) {read.atr.toFixed(2)} · levels ±1.5/±3 × ATR · window {bars.length} bars ·{" "}
                      {liquidity.blocked
                        ? `LIQUIDITY BLOCKED (${liquidity.reason})`
                        : `spread ${liquidity.features.spread?.toFixed(5) ?? "—"} · imbalance ${liquidity.features.imbalance?.toFixed(3) ?? "—"}`}
                    </div>
                  </div>
                );
              })}
            </div>
            <p className="mt-2 mb-0 font-mono text-[8.5px] uppercase tracking-[0.1em] text-muted">
              HYPOTHETICAL · NOT ROUTED · NO EXECUTION — these are research scenarios from verified bars, not orders and not advice to execute. This terminal has no order path; log a scenario on the Research Desk or run it in the Backtest Lab.
            </p>
          </>
        )}
      </div>
    </section>
  );
}
