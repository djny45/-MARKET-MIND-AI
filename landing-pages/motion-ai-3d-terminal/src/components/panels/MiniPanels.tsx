"use client";

/**
 * Mini Panels — a row of compact research cards from the reference order-flow
 * feature set (TPO/time-at-price, liquidity profile, delta ladder, breadth,
 * backtest leaderboard, methods catalog). All data is verified: public L2
 * book, verified 1m bars, or five-market quotes. No simulations.
 */
import { useEffect, useMemo, useState } from "react";
import { useBars, useMicrostructure } from "@/lib/api/hooks";
import type { FiveMarketQuote } from "@/lib/quoteState";
import type { NormalizedBar } from "@/lib/api/types";
import { fetchSkillsCatalog, type SkillsCatalog } from "@/lib/skillsCatalog";
import { backtestProvenance, type BacktestBar } from "@/lib/backtest";
import { detectChartPatterns } from "@/lib/patterns";
import type { LeagueRow } from "@/lib/supervisor";
import { summarizeBindings, type AgentSkillBinding } from "@/lib/skillsBinding";

const UP = "#089981";
const DOWN = "#F23645";
const AMBER = "#f5a400";

function toBacktestBars(bars: NormalizedBar[] | undefined): BacktestBar[] {
  if (!bars) return [];
  return bars
    .filter((b) => b.close > 0)
    .map((b) => ({ timestamp: new Date(b.time * 1000).toISOString(), open: b.open, high: b.high, low: b.low, close: b.close, volume: b.volume }));
}

function Card({ title, right, children, footer }: { title: string; right?: string; children: React.ReactNode; footer?: string }) {
  return (
    <div className="rounded-sm border border-line/60">
      <div className="flex items-center justify-between border-b border-line/50 px-1.5 py-1">
        <span className="font-mono text-[8.5px] uppercase tracking-[0.08em] text-muted">{title}</span>
        {right ? <span className="font-mono text-[8.5px] text-muted">{right}</span> : null}
      </div>
      <div className="px-1.5 py-1">{children}</div>
      {footer ? <div className="border-t border-line/40 px-1.5 py-1 font-mono text-[8px] text-muted/80">{footer}</div> : null}
    </div>
  );
}

/** TPO: time spent at each price level (rounded), from verified 1m bars. */
function TpoCard({ symbol }: { symbol: string }) {
  const query = useBars(symbol, "1m");
  const bars = useMemo(() => toBacktestBars(query.data?.data), [query.data]);
  const tpo = useMemo(() => {
    if (bars.length < 60) return null;
    const counts = new Map<number, number>();
    for (const bar of bars) {
      const level = Math.round(bar.close);
      counts.set(level, (counts.get(level) ?? 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 12);
  }, [bars]);
  if (bars.length < 60) {
    return <Card title="TPO · time at price" right={`${symbol} 1m`} footer="verified 1m bars · research only">
      <p className="m-0 font-mono text-[9px] text-muted">Loading verified 1m bars…</p>
    </Card>;
  }
  const max = Math.max(1, ...tpo!.map(([, n]) => n));
  return (
    <Card title="TPO · time at price" right={`${symbol} 1m`} footer="verified 1m bars · rounded levels · descriptive">
      <div className="space-y-0.5 font-mono text-[8.5px] tabular-nums">
        {tpo!.map(([level, n]) => (
          <div key={level} className="flex items-center gap-1">
            <span className="w-14 text-right text-muted">{level}</span>
            <span className="h-2" style={{ width: `${(n / max) * 100}%`, minWidth: 4, background: `${AMBER}99` }} aria-hidden="true" />
            <span className="ml-auto text-muted">{n}</span>
          </div>
        ))}
      </div>
    </Card>
  );
}

/** Liquidity profile: cumulative visible depth by price bucket from the L2 book. */
function LiquidityCard({ symbol }: { symbol: string }) {
  const feed = useMicrostructure(symbol);
  const book = feed.data?.data;
  const buckets = useMemo(() => {
    if (!book || (book.bids.length === 0 && book.asks.length === 0)) return null;
    const levels = [...book.bids, ...book.asks];
    const map = new Map<number, number>();
    for (const level of levels) {
      const key = Math.round(level.price * 100);
      map.set(key, (map.get(key) ?? 0) + level.quantity);
    }
    return [...map.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10).map(([key, qty]) => ({ price: key / 100, qty }));
  }, [book]);
  if (!buckets) {
    return <Card title="Liquidity profile" right={symbol} footer="public L2 depth · descriptive">
      <p className="m-0 font-mono text-[9px] text-muted">No verified book levels right now.</p>
    </Card>;
  }
  const max = Math.max(1, ...buckets.map((b) => b.qty));
  return (
    <Card title="Liquidity profile" right={symbol} footer="public L2 depth · descriptive">
      <div className="space-y-0.5 font-mono text-[8.5px] tabular-nums">
        {buckets.map((b) => (
          <div key={b.price} className="flex items-center gap-1">
            <span className="w-16 text-right text-muted">{b.price.toFixed(0)}</span>
            <span className="h-2" style={{ width: `${(b.qty / max) * 100}%`, minWidth: 4, background: `${AMBER}99` }} aria-hidden="true" />
            <span className="ml-auto text-muted">{b.qty.toFixed(3)}</span>
          </div>
        ))}
      </div>
    </Card>
  );
}

/** Delta ladder: net per side from the same book (bid depth vs ask depth). */
function DeltaCard({ symbol }: { symbol: string }) {
  const feed = useMicrostructure(symbol);
  const book = feed.data?.data;
  const ladder = useMemo(() => {
    if (!book) return null;
    const bidQty = book.bids.reduce((acc, l) => acc + l.quantity, 0);
    const askQty = book.asks.reduce((acc, l) => acc + l.quantity, 0);
    return { bidQty, askQty, spread: book.spread, mid: book.mid };
  }, [book]);
  if (!ladder) {
    return <Card title="Delta ladder" right={symbol} footer="public L2 · descriptive">
      <p className="m-0 font-mono text-[9px] text-muted">No verified book right now.</p>
    </Card>;
  }
  const max = Math.max(1, ladder.bidQty, ladder.askQty);
  return (
    <Card title="Delta ladder" right={symbol} footer="bid depth vs ask depth · descriptive">
      <div className="space-y-0.5 font-mono text-[8.5px] tabular-nums">
        <div className="flex items-center gap-1">
          <span className="w-14 text-right text-muted">bids</span>
          <span className="h-2" style={{ width: `${(ladder.bidQty / max) * 100}%`, minWidth: 4, background: `${UP}aa` }} aria-hidden="true" />
          <span className="ml-auto" style={{ color: UP }}>{ladder.bidQty.toFixed(4)}</span>
        </div>
        <div className="flex items-center gap-1">
          <span className="w-14 text-right text-muted">asks</span>
          <span className="h-2" style={{ width: `${(ladder.askQty / max) * 100}%`, minWidth: 4, background: `${DOWN}aa` }} aria-hidden="true" />
          <span className="ml-auto" style={{ color: DOWN }}>{ladder.askQty.toFixed(4)}</span>
        </div>
        <div className="pt-1 text-muted">spread {ladder.spread === null ? "—" : ladder.spread} · mid {ladder.mid?.toFixed(2) ?? "—"}</div>
      </div>
    </Card>
  );
}

/** Breadth summary across verified quotes. */
function BreadthCard({ quotes }: { quotes: FiveMarketQuote[] }) {
  const usable = quotes.filter((q) => q.status !== "UNAVAILABLE" && q.last !== null);
  const up = usable.filter((q) => (q.change_pct ?? 0) > 0).length;
  const down = usable.filter((q) => (q.change_pct ?? 0) < 0).length;
  const flat = usable.length - up - down;
  const top = [...usable].sort((a, b) => Math.abs(b.change_pct ?? 0) - Math.abs(a.change_pct ?? 0)).slice(0, 3);
  return (
    <Card title="Market breadth" right={`${usable.length} quotes`} footer="verified five-market quotes">
      <div className="font-mono text-[9px] tabular-nums">
        <div style={{ color: UP }}>up {up}</div>
        <div style={{ color: DOWN }}>down {down}</div>
        <div className="text-muted">flat {flat}</div>
      </div>
      <div className="mt-1 space-y-0.5 font-mono text-[8.5px] tabular-nums">
        {top.map((q) => (
          <div key={q.symbol} className="flex justify-between gap-1">
            <span className="text-muted">{q.symbol}</span>
            <span style={{ color: (q.change_pct ?? 0) >= 0 ? UP : DOWN }}>{(q.change_pct ?? 0) >= 0 ? "+" : ""}{(q.change_pct ?? 0).toFixed(2)}%</span>
          </div>
        ))}
      </div>
    </Card>
  );
}

/** Mini backtest leaderboard from a completed league (or the top agents' runs). */
function LeaderboardCard({ league, symbol }: { league: LeagueRow[] | null; symbol: string }) {
  const rows = useMemo(() => {
    if (!league) return [];
    return [...league].sort((a, b) => b.returnPct - a.returnPct);
  }, [league]);
  const worst = useMemo(() => rows.slice().sort((a, b) => a.returnPct - b.returnPct).slice(0, 5), [rows]);
  return (
    <Card title="Backtest leaderboard" right={symbol} footer={league ? backtestProvenance() : "run the league to populate"}>
      {league ? (
        <>
          <div className="font-mono text-[9px] tabular-nums">
            <div className="text-muted">top 5</div>
            {rows.slice(0, 5).map((row) => (
              <div key={row.agentId} className="flex justify-between gap-1">
                <span className="text-muted">{row.callsign}</span>
                <span style={{ color: row.returnPct >= 0 ? UP : DOWN }}>{row.returnPct >= 0 ? "+" : ""}{row.returnPct.toFixed(1)}%</span>
              </div>
            ))}
            <div className="mt-1 text-muted">bottom 5</div>
            {worst.map((row) => (
              <div key={`w-${row.agentId}`} className="flex justify-between gap-1">
                <span className="text-muted">{row.callsign}</span>
                <span style={{ color: DOWN }}>{row.returnPct.toFixed(1)}%</span>
              </div>
            ))}
          </div>
        </>
      ) : (
        <p className="m-0 font-mono text-[9px] text-muted">No league run yet — Supervisor tab runs the full league.</p>
      )}
    </Card>
  );
}

/** Chart-pattern scan over verified 1h bars: all detected patterns. */
function PatternScanCard({ symbol }: { symbol: string }) {
  const query = useBars(symbol, "1h");
  const bars = useMemo(() => toBacktestBars(query.data?.data), [query.data]);
  const patterns = useMemo(() => detectChartPatterns(bars, 120, 8), [bars]);
  if (bars.length < 40) {
    return (
      <Card title="Pattern scan" right={`${symbol} 1h`} footer="verified 1h bars · heuristic patterns · descriptive">
        <p className="m-0 font-mono text-[9px] text-muted">No verified 1h bars for this symbol.</p>
      </Card>
    );
  }
  return (
    <Card title="Pattern scan" right={`${symbol} 1h`} footer="heuristic geometry · not a probability · not an order">
      {patterns.length === 0 ? (
        <p className="m-0 font-mono text-[9px] text-muted">No classic pattern detected in the verified window.</p>
      ) : (
        <div className="space-y-0.5 font-mono text-[8.5px] tabular-nums">
          {patterns.map((pattern) => (
            <div key={`${pattern.kind}-${pattern.anchor}`} className="flex items-center justify-between gap-1">
              <span className="text-muted">{pattern.kind}</span>
              <span>conf {pattern.confidence.toFixed(2)}</span>
              <span className="text-muted">anchor {pattern.anchor.toFixed(0)}</span>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

/** Compulsory skill binding: every agent must be bound to a GitHub-backed skill. */
function SkillBindingCard({ bindings }: { bindings: AgentSkillBinding[] }) {
  const { total, bound, unbound } = summarizeBindings(bindings);
  const examples = bindings.filter((binding) => binding.status !== "bound").slice(0, 5);
  return (
    <Card
      title="Skill binding"
      right={`${bound}/${total} bound`}
      footer="compulsory policy · every agent must run with a GitHub-backed skill"
    >
      <div className="font-mono text-[9px] tabular-nums">
        <div style={{ color: UP }}>bound {bound}</div>
        <div style={{ color: unbound > 0 ? DOWN : "var(--muted)" }}>unbound {unbound}</div>
        {examples.length > 0 ? (
          <div className="mt-1 space-y-0.5 text-muted">
            {examples.map((example) => (
              <div key={example.agentId}>
                {example.callsign} · {example.status === "catalog_unavailable" ? "catalog unavailable" : example.skillId ? `skill ${example.skillId} not GitHub-backed` : "no skill declared"}
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </Card>
  );
}
  export function MiniPanels({
  quotes,
  symbol,
  book,
  league,
  bindings,
}: {
  quotes: FiveMarketQuote[];
  symbol: string;
  book: { spread: number | null; mid: number | null; bids: Array<{ price: number; quantity: number; total: number }>; asks: Array<{ price: number; quantity: number; total: number }> } | null;
  league: LeagueRow[] | null;
  bindings: AgentSkillBinding[];
}) {
  void book;
  return (
    <div className="grid grid-cols-2 gap-1 lg:grid-cols-3 xl:grid-cols-6" data-testid="mini-panels">
      <TpoCard symbol={symbol} />
      <LiquidityCard symbol={symbol} />
      <DeltaCard symbol={symbol} />
      <BreadthCard quotes={quotes} />
      <LeaderboardCard league={league} symbol={symbol} />
      <SkillBindingCard bindings={bindings} />
      <PatternScanCard symbol={symbol} />
    </div>
  );
}
