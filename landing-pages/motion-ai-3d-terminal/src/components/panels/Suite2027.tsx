"use client";

/**
 * 2027 SUITE — research surfaces built on the verified-data libs.
 *
 * Every number on every tab is computed from live/verified data already
 * fetched by the terminal (five-market quotes, public L2 book, verified
 * research bars) or from deterministic replays over those bars. Nothing
 * here is simulated, fabricated or presented as live trading.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useBars, useMicrostructure } from "@/lib/api/hooks";
import type { FiveMarketQuote } from "@/lib/quoteState";
import type { NormalizedBar } from "@/lib/api/types";
import {
  STRATEGY_FAMILIES,
  backtestProvenance,
  runBacktest,
  strategyForAgent,
  strategyLabel,
  workerNumericId,
  DEFAULT_COSTS,
  type BacktestBar,
  type BacktestResult,
  type Bias,
  type StrategyFamily,
} from "@/lib/backtest";
import { buildFootprint, type FootprintTrade } from "@/lib/footprint";
import {
  buildLeague,
  rotationStatus,
  sortLeague,
  auditLine,
  DEMOTE_MIN_TRADES,
  DEMOTE_RETURN_PCT,
  SUSPEND_RETURN_PCT,
  type LeagueRow,
  type LeagueSortKey,
  type RosterStatus,
} from "@/lib/supervisor";
import {
  parseCouncilIntent,
  findQuote,
  buildPriceResponse,
  buildBookSummary,
  buildHeatmapSummary,
  buildBacktestSummary,
  buildCouncilSummary,
  buildHelp,
  buildToolsResponse,
  buildUnknownResponse,
} from "@/lib/council";
import { listTemplateWorkers } from "@/lib/agentRegistry";
import { fetchSkillsCatalog, methodsSummary, type SkillsCatalog } from "@/lib/skillsCatalog";
import { boundAgentIds, resolveSkillBindings, summarizeBindings, type AgentSkillBinding } from "@/lib/skillsBinding";
import { MiniPanels } from "@/components/panels/MiniPanels";
import { DataSources } from "@/components/panels/DataSources";
import { HistoricalEodPanel } from "@/components/panels/HistoricalEodPanel";
import {
  AUTOPILOT_LEAGUE_CADENCE_MS,
  AUTOPILOT_QUOTE_CADENCE_MS,
  AUTOPILOT_STAGE_CADENCE_MS,
  applyAutoRotation,
  autopilotDisabledLine,
  autopilotEnabledLine,
  councilBroadcastLine,
  formatCountdown,
  leagueSkippedLine,
  leagueStartLine,
  nextRunAt,
  pickStageMover,
  quotesRefreshLine,
  stageLine,
  stageScenario,
  scenarioLine,
} from "@/lib/autopilot";

type TabKey = "heatmap" | "footprint" | "backtest" | "league" | "chat" | "sandbox" | "autopilot" | "minis" | "sources" | "hiseod";

const TABS: Array<{ key: TabKey; label: string }> = [
  { key: "heatmap", label: "HEATMAP" },
  { key: "footprint", label: "FOOTPRINT" },
  { key: "backtest", label: "BACKTEST LAB" },
  { key: "sandbox", label: "SANDBOX" },
  { key: "league", label: "SUPERVISOR" },
  { key: "chat", label: "COUNCIL CHAT" },
  { key: "autopilot", label: "AUTOPILOT" },
  { key: "minis", label: "MINI PANELS" },
  { key: "sources", label: "DATA SOURCES" },
  { key: "hiseod", label: "HIST EOD" },
];

const UP = "#089981";
const DOWN = "#F23645";
const AMBER = "#f5a400";

const CRYPTO_SYMBOLS = ["BTCUSD", "ETHUSD", "SOLUSD", "BNBUSD"];
const INTERVALS = ["15m", "1h", "4h", "1d"];

type ChatLine = { role: "user" | "council"; text: string; provenance: string };

function fmtPct(value: number): string {
  return `${value < 0 ? "−" : "+"}${Math.abs(value).toFixed(1)}%`;
}

function fmtTime(ms: number): string {
  return new Date(ms).toISOString().slice(11, 19);
}

function barsToBacktestBars(bars: NormalizedBar[] | undefined): BacktestBar[] {
  if (!bars) return [];
  return bars
    .filter((b) => Number.isFinite(b.open) && Number.isFinite(b.close) && b.close > 0)
    .map((b) => ({
      timestamp: new Date(b.time * 1000).toISOString(),
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
      volume: b.volume,
    }));
}

/* ————————————————————————— Equity curve ————————————————————————— */

function EquityCurve({ points, height = 64 }: { points: number[]; height?: number }) {
  if (points.length < 2) return null;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const w = 100;
  const coords = points
    .map((p, i) => `${(i / (points.length - 1)) * w},${(1 - (p - min) / span) * height}`)
    .join(" ");
  const last = points[points.length - 1]!;
  const stroke = last >= points[0]! ? UP : DOWN;
  return (
    <svg viewBox={`0 0 ${w} ${height}`} preserveAspectRatio="none" className="h-16 w-full" aria-hidden="true">
      <polyline fill="none" stroke={stroke} strokeWidth="0.8" vectorEffect="non-scaling-stroke" points={coords} />
    </svg>
  );
}

/* ————————————————————————— 1 · Heatmap ————————————————————————— */

function HeatmapView({ quotes, onSelect }: { quotes: FiveMarketQuote[]; onSelect: (symbol: string) => void }) {
  const tiles = quotes.map((quote) => {
    const unavailable = quote.status === "UNAVAILABLE" || quote.last === null;
    const pct = quote.change_pct;
    const strength = pct === null ? 0 : Math.min(1, Math.abs(pct) / 4);
    const tint = pct === null || pct === 0
      ? "rgba(148,163,184,0.06)"
      : pct > 0
        ? `rgba(8,153,129,${0.08 + strength * 0.34})`
        : `rgba(242,54,69,${0.08 + strength * 0.34})`;
    return { quote, unavailable, pct, tint };
  });
  if (tiles.length === 0) {
    return <p className="m-0 font-mono text-[10px] text-muted">No verified quotes for the heatmap right now.</p>;
  }
  return (
    <div>
      <div className="grid grid-cols-3 gap-1 sm:grid-cols-4 lg:grid-cols-5">
        {tiles.map(({ quote, unavailable, pct, tint }) => (
          <button
            key={quote.symbol}
            type="button"
            disabled={unavailable}
            onClick={() => onSelect(quote.symbol)}
            title={
              unavailable
                ? `${quote.symbol} — UNAVAILABLE (${quote.reason ?? "no verified provenance"})`
                : `${quote.symbol} · source ${quote.source ?? "unknown"} · retrieved ${quote.retrieved_at ?? "unknown"} · verified five-market quote`
            }
            className="rounded-sm border border-line/60 px-2 py-1.5 text-left transition-colors hover:border-line disabled:cursor-default"
            style={{ background: unavailable ? "rgba(148,163,184,0.04)" : tint }}
          >
            <div className="flex items-center justify-between gap-1">
              <span className="truncate text-[10px] font-semibold text-foreground">{quote.symbol}</span>
              <span className="font-mono text-[9px] tabular-nums" style={{ color: unavailable ? "var(--muted)" : pct !== null && pct < 0 ? DOWN : pct !== null && pct > 0 ? UP : "var(--muted)" }}>
                {unavailable ? "—" : pct === null ? "—" : `${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%`}
              </span>
            </div>
            <div className="mt-0.5 flex items-center justify-between gap-1">
              <span className="font-mono text-[9px] tabular-nums text-muted">
                {unavailable ? "UNAVAILABLE" : (quote.last ?? 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}
              </span>
              <span className="text-[8px] uppercase text-muted/80">{quote.market_group}</span>
            </div>
          </button>
        ))}
      </div>
      <p className="mt-2 mb-0 font-mono text-[8.5px] uppercase tracking-[0.1em] text-muted">
        verified five-market quotes · tile tint = |change_pct| · click a tile to stage the instrument
      </p>
    </div>
  );
}

/* ————————————————————————— 2 · Footprint ————————————————————————— */

function FootprintView({ symbol, mid, trades }: { symbol: string; mid: number | null; trades: Array<{ price: number; quantity: number; time: string; side: "buy" | "sell" }> }) {
  const analysis = useMemo(() => {
    if (trades.length === 0) return null;
    const mapped: FootprintTrade[] = trades
      .map((t) => ({ timeMs: Date.parse(t.time), price: t.price, quantity: t.quantity, side: t.side }))
      .filter((t) => Number.isFinite(t.timeMs) && Number.isFinite(t.price) && t.quantity > 0);
    if (mapped.length === 0) return null;
    return buildFootprint(mapped, { bucketMs: 15 * 60_000, mid, priceDecimals: 2 });
  }, [trades, mid]);

  if (!analysis || analysis.buckets.length === 0) {
    return <p className="m-0 font-mono text-[10px] text-muted">No verified prints for {symbol} right now — nothing shown rather than estimated clusters.</p>;
  }
  const buckets = analysis.buckets.slice(-3).reverse();
  return (
    <div>
      <div className="mb-2 flex flex-wrap gap-3 font-mono text-[9px] text-muted">
        <span>prints {analysis.tradeCount}</span>
        <span>delta <span style={{ color: analysis.totalDelta >= 0 ? UP : DOWN }}>{analysis.totalDelta.toFixed(4)}</span></span>
        <span>CVD (last) <span style={{ color: (analysis.cvd[analysis.cvd.length - 1] ?? 0) >= 0 ? UP : DOWN }}>{(analysis.cvd[analysis.cvd.length - 1] ?? 0).toFixed(4)}</span></span>
        <span>POC {analysis.pocPrice !== null ? analysis.pocPrice.toFixed(2) : "—"} · {analysis.pocVolume.toFixed(4)} vol</span>
        <span>unclassified {analysis.unclassifiedVolume.toFixed(4)}</span>
      </div>
      <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${Math.min(buckets.length, 3)}, minmax(0, 1fr))` }}>
        {buckets.map((bucket) => (
          <div key={bucket.startMs} className="rounded-sm border border-line/60">
            <div className="flex items-center justify-between border-b border-line/50 px-1.5 py-1 font-mono text-[8.5px] text-muted">
              <span>{new Date(bucket.startMs).toISOString().slice(11, 16)}–{new Date(bucket.endMs).toISOString().slice(11, 16)}</span>
              <span style={{ color: bucket.delta >= 0 ? UP : DOWN }}>Δ {bucket.delta.toFixed(3)}</span>
            </div>
            <div className="px-1.5 py-1">
              {bucket.cells.slice(0, 10).map((cell) => (
                <div key={cell.price} className="flex items-center justify-between gap-1 py-[0.5px] font-mono text-[8.5px] tabular-nums" style={{ borderBottom: cell.stacked ? `1px solid ${AMBER}66` : undefined }}>
                  <span style={{ color: cell.stacked ? AMBER : "var(--muted)" }}>{cell.price.toFixed(2)}</span>
                  <span style={{ color: UP }}>{cell.buyVolume.toFixed(3)}</span>
                  <span className="text-muted/70">×</span>
                  <span style={{ color: DOWN }}>{cell.sellVolume.toFixed(3)}</span>
                </div>
              ))}
              {bucket.cells.length > 10 ? (
                <p className="mb-0 mt-1 font-mono text-[8px] text-muted/70">+{bucket.cells.length - 10} more levels</p>
              ) : null}
            </div>
          </div>
        ))}
      </div>
      <p className="mt-2 mb-0 font-mono text-[8.5px] uppercase tracking-[0.1em] text-muted">
        public trade prints · aggressor inferred from ladder mid · amber = 3× diagonal stack · POC = session high-volume level · descriptive research only
      </p>
    </div>
  );
}

/* ————————————————————————— 3 · Backtest lab ————————————————————————— */

function MetricsGrid({ result }: { result: BacktestResult }) {
  const cells: Array<[string, string]> = [
    ["return", fmtPct(result.totalReturnPct)],
    ["max DD", result.maxDrawdownPct === 0 ? "0.0%" : `−${result.maxDrawdownPct.toFixed(1)}%`],
    ["win rate", `${result.winRatePct.toFixed(0)}%`],
    ["trades", String(result.tradeCount)],
    ["sharpe /bar", result.sharpe === null ? "—" : result.sharpe.toFixed(2)],
    ["bars", String(result.barsConsumed)],
  ];
  return (
    <div className="grid grid-cols-3 gap-1 sm:grid-cols-6">
      {cells.map(([label, value]) => (
        <div key={label} className="rounded-sm border border-line/60 px-1.5 py-1">
          <div className="text-[8px] uppercase tracking-[0.08em] text-muted">{label}</div>
          <div className="font-mono text-[11px] tabular-nums text-foreground">{value}</div>
        </div>
      ))}
    </div>
  );
}

function BacktestView({ bars, state, detail }: { bars: BacktestBar[]; state: string; detail: string | null }) {
  const [symbol, setSymbol] = useState("BTCUSD");
  const [interval, setInterval] = useState("4h");
  const [family, setFamily] = useState<StrategyFamily>("trend_sma");
  const query = useBars(symbol, interval);
  const qBars = useMemo(() => barsToBacktestBars(query.data?.data), [query.data]);
  const params = useMemo(() => {
    if (family === "trend_sma") return { family, fast: 20, slow: 50 };
    if (family === "momentum_roc") return { family, window: 12 };
    if (family === "mean_reversion_z") return { family, window: 20, threshold: 2 };
    if (family === "breakout_nbar") return { family, window: 20 };
    return { family, window: 14, threshold: 1 };
  }, [family]);
  const result = useMemo(() => (qBars.length > 30 ? runBacktest(qBars, params, DEFAULT_COSTS, "both") : null), [qBars, params]);

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <select value={symbol} onChange={(e) => setSymbol(e.target.value)} className="rounded-sm border border-line/70 bg-transparent px-1.5 py-1 font-mono text-[10px] text-foreground">
          {CRYPTO_SYMBOLS.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <select value={interval} onChange={(e) => setInterval(e.target.value)} className="rounded-sm border border-line/70 bg-transparent px-1.5 py-1 font-mono text-[10px] text-foreground">
          {INTERVALS.map((i) => <option key={i} value={i}>{i}</option>)}
        </select>
        <select value={family} onChange={(e) => setFamily(e.target.value as StrategyFamily)} className="rounded-sm border border-line/70 bg-transparent px-1.5 py-1 font-mono text-[10px] text-foreground">
          {STRATEGY_FAMILIES.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
        <span className="font-mono text-[9px] text-muted">{strategyLabel(params)} · {qBars.length} bars</span>
      </div>
      {qBars.length <= 30 ? (
        <p className="m-0 font-mono text-[10px] text-muted">
          {query.isLoading || state === "loading" ? "Loading verified bars…" : `Not enough verified bars for ${symbol} ${interval} (${detail ?? state}). Nothing replayed rather than fabricated.`}
        </p>
      ) : result ? (
        <>
          <MetricsGrid result={result} />
          <div className="mt-2">
            <EquityCurve points={result.equityCurve} />
          </div>
        </>
      ) : null}
      <p className="mt-2 mb-0 font-mono text-[8.5px] uppercase tracking-[0.1em] text-muted">
        {backtestProvenance(DEFAULT_COSTS)} · historical replay research only — no orders were or can be placed
      </p>
    </div>
  );
}

/* ————————————————————————— 4 · Supervisor league ————————————————————————— */

type LeagueProgress = { done: number; total: number } | null;

function SupervisorView({
  league,
  progress,
  running,
  onRunLeague,
  onCancelLeague,
  overrides,
  onOverrides,
  audit,
  onAudit,
  barsLabel,
}: {
  league: LeagueRow[] | null;
  progress: LeagueProgress;
  running: boolean;
  onRunLeague: () => void;
  onCancelLeague: () => void;
  overrides: Record<number, RosterStatus>;
  onOverrides: (next: Record<number, RosterStatus>) => void;
  audit: string[];
  onAudit: (line: string) => void;
  barsLabel: string;
}) {
  const [sortKey, setSortKey] = useState<LeagueSortKey>("return");
  const [showDemoted, setShowDemoted] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const undoRef = useRef<Record<number, RosterStatus> | null>(null);
  const [canUndo, setCanUndo] = useState(false);

  const rows = useMemo(() => {
    if (!league) return [];
    const sorted = sortLeague(league, sortKey, "desc");
    const withStatus = sorted.map((row) => ({ row, status: (overrides[row.agentId] ?? rotationStatus(row)) as RosterStatus }));
    return showDemoted ? withStatus : withStatus.filter((item) => item.status === "active");
  }, [league, sortKey, overrides, showDemoted]);

  const nonProfitable = useMemo(() => {
    if (!league) return [];
    return league.filter((row) => rotationStatus(row) !== "active");
  }, [league]);

  const setStatus = (row: LeagueRow, status: RosterStatus, action: "demoted" | "suspended" | "reinstated", operator: "manual" | "bulk") => {
    onOverrides({ ...overrides, [row.agentId]: status });
    onAudit(auditLine(row, action, operator));
  };

  const removeNonProfitable = () => {
    if (!league || nonProfitable.length === 0) return;
    undoRef.current = { ...overrides };
    const next: Record<number, RosterStatus> = { ...overrides };
    for (const row of nonProfitable) {
      const rule = rotationStatus(row);
      next[row.agentId] = rule;
      onAudit(auditLine(row, rule === "suspended" ? "suspended" : "demoted", "bulk"));
    }
    onOverrides(next);
    setCanUndo(true);
  };

  const undo = () => {
    if (undoRef.current) {
      onOverrides(undoRef.current);
      undoRef.current = null;
      setCanUndo(false);
      onAudit(`audit: bulk roster change undone · operator manual · ${new Date().toISOString().slice(11, 19)} UTC`);
    }
  };

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={running ? onCancelLeague : onRunLeague}
          className="rounded-sm border border-line/70 px-2 py-1 font-mono text-[9px] uppercase tracking-[0.08em]"
          style={{ color: AMBER, borderColor: `${AMBER}66` }}
        >
          {running ? "CANCEL LEAGUE" : "RUN FULL LEAGUE"}
        </button>
        <button
          type="button"
          onClick={removeNonProfitable}
          disabled={!league || nonProfitable.length === 0}
          className="rounded-sm border border-line/70 px-2 py-1 font-mono text-[9px] uppercase tracking-[0.08em] disabled:opacity-40"
          style={{ color: DOWN }}
        >
          REMOVE NON-PROFITABLE ({nonProfitable.length})
        </button>
        {canUndo ? (
          <button type="button" onClick={undo} className="rounded-sm border border-line/70 px-2 py-1 font-mono text-[9px] uppercase text-muted">
            UNDO
          </button>
        ) : null}
        <label className="flex items-center gap-1 font-mono text-[9px] text-muted">
          <input type="checkbox" checked={showDemoted} onChange={(e) => setShowDemoted(e.target.checked)} />
          show demoted
        </label>
        <label className="flex items-center gap-1 font-mono text-[9px] text-muted">
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
          all rows
        </label>
        <span className="font-mono text-[9px] text-muted">
          {progress ? `running ${progress.done}/${progress.total}…` : league ? `${league.length} agents replayed · window ${barsLabel}` : "no league run yet"}
        </span>
      </div>

      {league ? (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse font-mono text-[9px] tabular-nums">
            <thead>
              <tr className="border-b border-line/60 text-left text-muted uppercase">
                {(["agent", "return", "trades", "sharpe", "winRate"] as LeagueSortKey[]).map((key) => (
                  <th key={key} className="cursor-pointer py-1 pr-2 font-normal" onClick={() => setSortKey(key)}>
                    {key === "winRate" ? "win %" : key === "return" ? "return" : key === "trades" ? "trades" : key}{sortKey === key ? " ▾" : ""}
                  </th>
                ))}
                <th className="py-1 pr-2 font-normal">desk · strategy</th>
                <th className="py-1 pr-2 font-normal">status</th>
                <th className="py-1 font-normal">roster</th>
              </tr>
            </thead>
            <tbody>
              {(showAll ? rows : rows.slice(0, 25)).map(({ row, status }) => (
                <tr key={row.agentId} className="border-b border-line/30" style={{ opacity: status === "active" ? 1 : 0.55 }}>
                  <td className="py-1 pr-2">
                    <span className="text-foreground">{row.callsign}</span>{" "}
                    <span className="text-muted">{row.codename}</span>
                  </td>
                  <td className="py-1 pr-2" style={{ color: row.returnPct >= 0 ? UP : DOWN }}>{fmtPct(row.returnPct)}</td>
                  <td className="py-1 pr-2 text-muted">{row.trades}</td>
                  <td className="py-1 pr-2 text-muted">{row.sharpe === null ? "—" : row.sharpe.toFixed(2)}</td>
                  <td className="py-1 pr-2 text-muted">{row.winRatePct.toFixed(0)}%</td>
                  <td className="py-1 pr-2 text-muted">{row.department.replaceAll("_", " ")} · {row.strategyLabel}</td>
                  <td className="py-1 pr-2">
                    <span style={{ color: status === "active" ? UP : status === "suspended" ? DOWN : AMBER }}>{status}</span>
                  </td>
                  <td className="py-1">
                    {status === "active" ? (
                      <button type="button" className="border border-line/60 px-1 py-[1px] text-[8px] uppercase text-muted" onClick={() => setStatus(row, "demoted", "demoted", "manual")}>demote</button>
                    ) : (
                      <button type="button" className="border border-line/60 px-1 py-[1px] text-[8px] uppercase text-muted" onClick={() => setStatus(row, "active", "reinstated", "manual")}>reinstate</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {rows.length === 0 ? <p className="m-0 mt-2 font-mono text-[10px] text-muted">No active rows — enable “show demoted”.</p> : null}
        </div>
      ) : (
        <p className="m-0 font-mono text-[10px] text-muted">Run the full league to replay every agent&apos;s deterministic strategy over the verified bar series.</p>
      )}

      <p className="mt-2 mb-0 font-mono text-[8.5px] uppercase tracking-[0.1em] text-muted">
        roster management · backtest-based · demote: return &lt; {DEMOTE_RETURN_PCT}% &amp; trades ≥ {DEMOTE_MIN_TRADES} · suspend: return &lt; {SUSPEND_RETURN_PCT}% · {backtestProvenance(DEFAULT_COSTS)}
      </p>
      <p className="mt-1 mb-0 font-mono text-[8.5px] text-muted/80">
        Demotion changes the research roster only. It does not alter any market position because no execution path exists.
      </p>
      {audit.length > 0 ? (
        <div className="mt-2 max-h-24 overflow-y-auto rounded-sm border border-line/50 px-2 py-1 font-mono text-[8.5px] text-muted">
          {audit.slice(-12).reverse().map((line, i) => <div key={`${line}-${i}`}>{line}</div>)}
        </div>
      ) : null}
    </div>
  );
}

/* ————————————————————————— 5 · Council chat ————————————————————————— */

function ChatView({
  quotes,
  symbols,
  bars,
  barsMeta,
  league,
  selectedSymbol,
  book,
}: {
  quotes: FiveMarketQuote[];
  symbols: string[];
  bars: BacktestBar[];
  barsMeta: { symbol: string; interval: string };
  league: LeagueRow[] | null;
  selectedSymbol: string;
  book: { spread: number | null; mid: number | null; bids: Array<{ quantity: number }>; asks: Array<{ quantity: number }>; source?: string | null } | null;
}) {
  const [lines, setLines] = useState<ChatLine[]>([]);
  const [input, setInput] = useState("");
  const [catalog, setCatalog] = useState<SkillsCatalog | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchSkillsCatalog().then((result) => {
      if (!cancelled) setCatalog(result);
    }).catch(() => {
      if (!cancelled) setCatalog({ available: false, count: 0, skills: [], source: "unavailable", detail: "fetch failed" });
    });
    return () => { cancelled = true; };
  }, []);

  const ask = (question: string) => {
    const text = question.trim();
    if (!text) return;
    const intent = parseCouncilIntent(text, symbols);
    let reply: { text: string; provenance: string };
    switch (intent.kind) {
      case "price": {
        const symbol = intent.symbol ?? selectedSymbol;
        reply = buildPriceResponse(findQuote(quotes, symbol), symbol);
        break;
      }
      case "book": {
        const symbol = intent.symbol ?? selectedSymbol;
        reply = buildBookSummary(book, symbol);
        break;
      }
      case "heatmap":
        reply = buildHeatmapSummary(quotes);
        break;
      case "backtest": {
        const agentRef = intent.agentRef;
        if (agentRef && bars.length > 30) {
          const workers = listTemplateWorkers();
          const worker = workers.find((w) => w.id === agentRef.toLowerCase());
          const symbol = intent.symbol ?? barsMeta.symbol;
          if (worker) {
            const numericId = workerNumericId(worker.id);
            const params = strategyForAgent(worker, numericId);
            const result = runBacktest(bars, params, DEFAULT_COSTS, "both");
            reply = buildBacktestSummary(symbol, barsMeta.interval, strategyLabel(params), result, worker.name);
            break;
          }
        }
        const top3 = league ? sortLeague(league, "return", "desc").slice(0, 3) : [];
        reply = buildCouncilSummary(top3, barsMeta.symbol, barsMeta.interval);
        break;
      }
      case "tools":
        reply = buildToolsResponse(methodsSummary(catalog ?? { available: false, count: 0, skills: [], source: "unavailable", detail: "catalog loading" }));
        break;
      case "help":
        reply = buildHelp();
        break;
      default:
        reply = buildUnknownResponse();
    }
    setLines((prev) => [...prev, { role: "user", text, provenance: "" }, { role: "council", text: reply.text, provenance: reply.provenance }]);
  };

  return (
    <div className="flex h-72 flex-col">
      <div className="mb-2 flex-1 overflow-y-auto rounded-sm border border-line/50 px-2 py-1">
        {lines.length === 0 ? (
          <p className="m-0 font-mono text-[10px] text-muted">
            Ask the council about a verified quote, an order book, the heatmap, a backtest, or the methods the desk uses. Try “price of BTCUSD”, “backtest worker_007 on BTCUSD”, “what methodology is behind the backtest”.
          </p>
        ) : (
          lines.map((line, i) => (
            <div key={i} className="mb-1.5">
              <div className="font-mono text-[8px] uppercase tracking-[0.08em]" style={{ color: line.role === "user" ? AMBER : "var(--muted)" }}>{line.role === "user" ? "operator" : "council"}</div>
              <div className="whitespace-pre-wrap text-[11px] text-foreground">{line.text}</div>
              {line.provenance ? <div className="font-mono text-[8px] text-muted/80">{line.provenance}</div> : null}
            </div>
          ))
        )}
      </div>
      <form
        className="flex items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          ask(input);
          setInput("");
        }}
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="ask the council — deterministic answers from verified data"
          className="flex-1 rounded-sm border border-line/70 bg-transparent px-2 py-1 font-mono text-[10px] text-foreground placeholder:text-muted/60"
          aria-label="Ask the council"
        />
        <button type="submit" className="rounded-sm border border-line/70 px-2 py-1 font-mono text-[9px] uppercase" style={{ color: AMBER }}>ask</button>
      </form>
      <p className="mt-1.5 mb-0 font-mono text-[8.5px] uppercase tracking-[0.1em] text-muted">
        deterministic research answers · no LLM · every reply carries its provenance footer
      </p>
    </div>
  );
}

/* ————————————————————————— 6 · Sandbox ————————————————————————— */

function SandboxView({ bars, detail }: { bars: BacktestBar[]; detail: string }) {
  const [family, setFamily] = useState<StrategyFamily>("trend_sma");
  const [fast, setFast] = useState(20);
  const [slow, setSlow] = useState(50);
  const [window, setWindow] = useState(20);
  const [threshold, setThreshold] = useState(2);
  const [bias, setBias] = useState<Bias>("both");
  const [feeBps, setFeeBps] = useState(2);
  const [slippageBps, setSlippageBps] = useState(1);
  const [previous, setPrevious] = useState<BacktestResult | null>(null);

  const params = useMemo(() => {
    if (family === "trend_sma") return { family, fast, slow };
    if (family === "momentum_roc") return { family, window };
    if (family === "mean_reversion_z") return { family, window, threshold };
    if (family === "breakout_nbar") return { family, window };
    return { family, window, threshold };
  }, [family, fast, slow, window, threshold]);
  const costs = useMemo(() => ({ feeBps, slippageBps }), [feeBps, slippageBps]);
  const result = useMemo(() => (bars.length > 30 ? runBacktest(bars, params, costs, bias) : null), [bars, params, costs, bias]);

  if (bars.length <= 30) {
    return <p className="m-0 font-mono text-[10px] text-muted">Not enough verified bars for the sandbox right now ({detail || "no data"}). Nothing replayed rather than fabricated.</p>;
  }
  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-2 font-mono text-[9px]">
        <select value={family} onChange={(e) => setFamily(e.target.value as StrategyFamily)} className="rounded-sm border border-line/70 bg-transparent px-1.5 py-1 text-foreground">
          {STRATEGY_FAMILIES.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
        {family === "trend_sma" ? (
          <>
            <label className="text-muted">fast <input type="number" min={2} max={60} value={fast} onChange={(e) => setFast(Number(e.target.value) || 2)} className="w-12 rounded-sm border border-line/70 bg-transparent px-1 py-0.5 text-foreground" /></label>
            <label className="text-muted">slow <input type="number" min={3} max={200} value={slow} onChange={(e) => setSlow(Number(e.target.value) || 3)} className="w-12 rounded-sm border border-line/70 bg-transparent px-1 py-0.5 text-foreground" /></label>
          </>
        ) : (
          <label className="text-muted">window <input type="number" min={3} max={100} value={window} onChange={(e) => setWindow(Number(e.target.value) || 3)} className="w-12 rounded-sm border border-line/70 bg-transparent px-1 py-0.5 text-foreground" /></label>
        )}
        {family === "mean_reversion_z" || family === "volatility_atr" ? (
          <label className="text-muted">threshold <input type="number" step={0.1} min={0.5} max={5} value={threshold} onChange={(e) => setThreshold(Number(e.target.value) || 0.5)} className="w-12 rounded-sm border border-line/70 bg-transparent px-1 py-0.5 text-foreground" /></label>
        ) : null}
        <select value={bias} onChange={(e) => setBias(e.target.value as Bias)} className="rounded-sm border border-line/70 bg-transparent px-1.5 py-1 text-foreground">
          <option value="both">both</option>
          <option value="long-only">long only</option>
          <option value="short-only">short only</option>
        </select>
        <label className="text-muted">fee bps <input type="number" min={0} max={50} step={0.5} value={feeBps} onChange={(e) => setFeeBps(Number(e.target.value) || 0)} className="w-12 rounded-sm border border-line/70 bg-transparent px-1 py-0.5 text-foreground" /></label>
        <label className="text-muted">slip bps <input type="number" min={0} max={50} step={0.5} value={slippageBps} onChange={(e) => setSlippageBps(Number(e.target.value) || 0)} className="w-12 rounded-sm border border-line/70 bg-transparent px-1 py-0.5 text-foreground" /></label>
        <button type="button" onClick={() => setPrevious(result)} className="rounded-sm border border-line/70 px-2 py-1 uppercase text-muted">pin A</button>
      </div>
      {result ? (
        <>
          <MetricsGrid result={result} />
          <div className="mt-2 grid grid-cols-2 gap-3">
            <div>
              <div className="label mb-1">current · {strategyLabel(params)}</div>
              <EquityCurve points={result.equityCurve} />
              <div className="font-mono text-[9px]" style={{ color: result.totalReturnPct >= 0 ? UP : DOWN }}>{fmtPct(result.totalReturnPct)}</div>
            </div>
            {previous ? (
              <div>
                <div className="label mb-1">A · {strategyLabel(previous.params)}</div>
                <EquityCurve points={previous.equityCurve} />
                <div className="font-mono text-[9px]" style={{ color: previous.totalReturnPct >= 0 ? UP : DOWN }}>
                  {fmtPct(previous.totalReturnPct)} ({fmtPct(result.totalReturnPct - previous.totalReturnPct)} vs now)
                </div>
              </div>
            ) : (
              <div className="font-mono text-[9px] text-muted">Pin A to compare a previous run against the current parameters.</div>
            )}
          </div>
        </>
      ) : null}
      <p className="mt-2 mb-0 font-mono text-[8.5px] uppercase tracking-[0.1em] text-muted">
        research sandbox · no live trading · {backtestProvenance(costs)}
      </p>
    </div>
  );
}

/* ————————————————————————— 7 · Autopilot ————————————————————————— */

function AutopilotView({
  quotes,
  running,
  onToggle,
  log,
  countdown,
  lastLeague,
}: {
  quotes: FiveMarketQuote[];
  running: boolean;
  onToggle: () => void;
  log: string[];
  countdown: string;
  lastLeague: string;
}) {
  const verified = quotes.filter((q) => q.status !== "UNAVAILABLE").length;
  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={onToggle}
          className="rounded-sm border px-2.5 py-1 font-mono text-[9px] uppercase tracking-[0.08em]"
          style={{ color: running ? AMBER : "var(--muted)", borderColor: running ? `${AMBER}88` : "var(--line)" }}
        >
          {running ? "AUTOPILOT ON" : "AUTOPILOT OFF"}
        </button>
        <span className="font-mono text-[9px] text-muted">
          {running ? `next league cycle in ${countdown} · ${verified} verified quotes in view` : "agents are idle — operator in control"}
        </span>
        {running ? <span className="font-mono text-[9px] text-muted">{lastLeague}</span> : null}
      </div>
      <div className="max-h-40 overflow-y-auto rounded-sm border border-line/50 px-2 py-1 font-mono text-[8.5px] text-muted">
        {log.length === 0 ? (
          <span>No operations yet. Toggle AUTOPILOT to let the council drive research operations (watch the log here).</span>
        ) : (
          log.slice(-20).reverse().map((line, i) => <div key={`${line}-${i}`}>{line}</div>)
        )}
      </div>
      <p className="mt-2 mb-0 font-mono text-[8.5px] uppercase tracking-[0.1em] text-muted">
        agent autopilot · research automation · no execution path — it cannot place, route or execute orders because no execution path exists
      </p>
    </div>
  );
}

/* ————————————————————————— Suite hub ————————————————————————— */

export function Suite2027({
  quotes,
  selectedSymbol,
  onSelectSymbol,
}: {
  quotes: FiveMarketQuote[];
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
}) {
  const [tab, setTab] = useState<TabKey>("heatmap");
  const symbols = useMemo(() => quotes.map((q) => q.symbol).filter(Boolean).sort((a, b) => b.length - a.length), [quotes]);
  const micro = useMicrostructure(selectedSymbol || "BTCUSD");
  const barsQuery = useBars("BTCUSD", "4h");
  const bars = useMemo(() => barsToBacktestBars(barsQuery.data?.data), [barsQuery.data]);
  const barsDetail = barsQuery.data?.detail ?? barsQuery.data?.state ?? "";

  const [league, setLeague] = useState<LeagueRow[] | null>(null);
  const [catalog, setCatalog] = useState<SkillsCatalog | null>(null);
  const bindings: AgentSkillBinding[] = useMemo(
    () => resolveSkillBindings(listTemplateWorkers(), catalog),
    [catalog],
  );

  useEffect(() => {
    let cancelled = false;
    fetchSkillsCatalog().then((result) => {
      if (!cancelled) setCatalog(result);
    }).catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);
  const [leagueProgress, setLeagueProgress] = useState<LeagueProgress>(null);
  const [leagueRunning, setLeagueRunning] = useState(false);
  const [overrides, setOverrides] = useState<Record<number, RosterStatus>>({});
  const [audit, setAudit] = useState<string[]>([]);
  const [userMessages, setUserMessages] = useState<ChatLine[]>([]);

  // The autopilot log lines live here so the Supervisor desk and the console
  // share the same ledger.
  const [autoLog, setAutoLog] = useState<string[]>([]);
  const pushAuto = useCallback((line: string) => {
    setAutoLog((prev) => [...prev.slice(-60), `${fmtTime(Date.now())} ${line}`]);
  }, []);

  // League run — chunked off the main thread of the render cycle so the UI
  // can show progress and be cancelled. Deterministic replay only.
  const leagueRunRef = useRef<number | null>(null);
  const runLeague = useCallback(() => {
    if (bars.length <= 30) return;
    if (leagueRunRef.current !== null) window.cancelAnimationFrame(leagueRunRef.current);
    const allWorkers = listTemplateWorkers();
    const bindingsForRun = resolveSkillBindings(allWorkers, catalog);
    const runnableIds = boundAgentIds(bindingsForRun);
    const { total, bound } = summarizeBindings(bindingsForRun);
    if (bound === 0) {
      setAudit((prev) => [...prev, `audit: league run blocked · 0 of ${total} agents bound to a GitHub-backed skill · compulsory skill policy`]);
      setLeagueRunning(false);
      return;
    }
    const workers = allWorkers.filter((w) => runnableIds.has(w.id)).map((w) => ({ id: w.id, name: w.name, department: w.department, specialty: w.specialty }));
    const rows: LeagueRow[] = [];
    let index = 0;
    const runTotal = workers.length;
    setLeagueRunning(true);
    setLeagueProgress({ done: 0, total: runTotal });
    const step = () => {
      const end = Math.min(runTotal, index + 40);
      const slice = workers.slice(index, end);
      rows.push(...buildLeague(slice, bars, "4h", "BTCUSD", DEFAULT_COSTS));
      index = end;
      setLeagueProgress({ done: index, total: runTotal });
      if (index < runTotal) {
        leagueRunRef.current = window.requestAnimationFrame(step);
      } else {
        setLeague(rows);
        setLeagueRunning(false);
        setLeagueProgress(null);
        leagueRunRef.current = null;
        setAudit((prev) => [...prev, `audit: league run completed · ${bound} of ${total} GitHub-bound agents replayed · window 500×4h · operator manual · ${new Date().toISOString().slice(11, 19)} UTC`]);
      }
    };
    leagueRunRef.current = window.requestAnimationFrame(step);
  }, [bars, catalog]);

  const cancelLeague = useCallback(() => {
    if (leagueRunRef.current !== null) {
      window.cancelAnimationFrame(leagueRunRef.current);
      leagueRunRef.current = null;
    }
    setLeagueRunning(false);
    setLeagueProgress(null);
    setAudit((prev) => [...prev, `audit: league run cancelled by operator · ${new Date().toISOString().slice(11, 19)} UTC`]);
  }, []);

  // ——— Autopilot loop: the council drives research operations on timers ———
  // The runner lives entirely inside timer callbacks (event-handler context):
  // nothing sets state synchronously in an effect body and nothing reads a
  // ref during render.
  const [autoOn, setAutoOn] = useState(false);
  const [clock, setClock] = useState<number | null>(null);
  const [lastCycleAt, setLastCycleAt] = useState<number | null>(null);
  const [lastLeagueNote, setLastLeagueNote] = useState<string>("");
  const lastRefreshRef = useRef<number | null>(null);
  const lastStageRef = useRef<number | null>(null);
  const lastCycleRef = useRef<number | null>(null);
  const loggedScenariosRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    if (!autoOn) return;
    const runDue = () => {
      const now = Date.now();
      setClock(now);
      // Quotes refresh cadence
      if (lastRefreshRef.current === null || now - lastRefreshRef.current >= AUTOPILOT_QUOTE_CADENCE_MS) {
        lastRefreshRef.current = now;
        const verified = quotes.filter((q) => q.status !== "UNAVAILABLE").length;
        pushAuto(quotesRefreshLine(verified, true));
      }
      // Stage the biggest verified mover
      if (lastStageRef.current === null || now - lastStageRef.current >= AUTOPILOT_STAGE_CADENCE_MS) {
        lastStageRef.current = now;
        const mover = pickStageMover(quotes);
        if (mover) {
          onSelectSymbol(mover.symbol);
          pushAuto(stageLine(mover));
          const scenario = stageScenario(mover);
          if (scenario && !loggedScenariosRef.current.has(scenario.symbol)) {
            loggedScenariosRef.current.add(scenario.symbol);
            pushAuto(scenarioLine(scenario));
          }
        }
      }
      // League cycle cadence
      if (lastCycleRef.current === null || now - lastCycleRef.current >= AUTOPILOT_LEAGUE_CADENCE_MS) {
        lastCycleRef.current = now;
        setLastCycleAt(now);
        if (bars.length > 30) {
          pushAuto(leagueStartLine("BTCUSD", "4h"));
          const rows = buildLeague(
            listTemplateWorkers().map((w) => ({ id: w.id, name: w.name, department: w.department, specialty: w.specialty })),
            bars, "4h", "BTCUSD", DEFAULT_COSTS,
          );
          setLeague(rows);
          setOverrides((prev) => {
            const { statuses, actions } = applyAutoRotation(rows, prev);
            for (const action of actions) pushAuto(action.line);
            if (actions.length > 0) setAudit((lines) => [...lines, ...actions.map((a) => a.line)]);
            return statuses;
          });
          const top = sortLeague(rows, "return", "desc")[0];
          if (top) {
            const broadcast = councilBroadcastLine(top);
            pushAuto(broadcast);
            setUserMessages((prev) => [...prev, { role: "council", text: broadcast, provenance: "backtest · hypothetical · verified bars · league cycle automated" }]);
            setLastLeagueNote(`last cycle ${new Date(now).toISOString().slice(11, 19)} UTC · top ${top.callsign} ${fmtPct(top.returnPct)}`);
          }
        } else {
          pushAuto(leagueSkippedLine("no verified bars loaded"));
        }
      }
    };
    const boot = setTimeout(runDue, 0);
    const timer = setInterval(runDue, 1000);
    return () => {
      clearTimeout(boot);
      clearInterval(timer);
    };
  }, [autoOn, quotes, bars, onSelectSymbol, pushAuto]);

  const toggleAutopilot = () => {
    setAutoOn((on) => {
      const next = !on;
      if (next) {
        lastRefreshRef.current = null;
        lastStageRef.current = null;
        lastCycleRef.current = null;
        setLastCycleAt(null);
        pushAuto(autopilotEnabledLine());
      } else {
        pushAuto(autopilotDisabledLine());
      }
      return next;
    });
  };

  const countdownNow = clock ?? lastCycleAt ?? 0;
  const countdown =
    autoOn && countdownNow > 0
      ? formatCountdown(Math.max(0, nextRunAt(countdownNow, lastCycleAt, AUTOPILOT_LEAGUE_CADENCE_MS) - countdownNow))
      : "--:--";

  const book = micro.data?.data
    ? { spread: micro.data.data.spread, mid: micro.data.data.mid, bids: micro.data.data.bids, asks: micro.data.data.asks, source: micro.data.data.source }
    : null;

  const footprintTrades = micro.data?.data?.trades ?? [];
  const footprintMid = micro.data?.data?.mid ?? null;

  return (
    <section className="inst-panel" aria-label="2027 suite" data-testid="suite-2027">
      <div className="inst-head">
        <span className="inst-title mono">2027 SUITE · HEATMAP · FOOTPRINT · BACKTEST · SUPERVISOR · SANDBOX · COUNCIL · AUTOPILOT</span>
        <span className="mono text-[8.5px] text-muted uppercase">verified data only · research-only · no execution</span>
      </div>
      <div className="inst-body" style={{ gap: 10 }}>
        <div className="flex flex-wrap gap-1" role="tablist" aria-label="2027 suite tabs">
          {TABS.map(({ key, label }) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
              className="rounded-sm border px-2 py-1 font-mono text-[9px] uppercase tracking-[0.06em]"
              style={{ color: tab === key ? AMBER : "var(--muted)", borderColor: tab === key ? `${AMBER}77` : "var(--line)" }}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === "heatmap" ? <HeatmapView quotes={quotes} onSelect={onSelectSymbol} /> : null}
        {tab === "footprint" ? <FootprintView symbol={selectedSymbol} mid={footprintMid} trades={footprintTrades} /> : null}
        {tab === "backtest" ? <BacktestView bars={bars} state={barsQuery.data?.state ?? "loading"} detail={barsDetail} /> : null}
        {tab === "sandbox" ? <SandboxView bars={bars} detail={barsDetail} /> : null}
        {tab === "league" ? (
          <SupervisorView
            league={league}
            progress={leagueProgress}
            running={leagueRunning}
            onRunLeague={runLeague}
            onCancelLeague={cancelLeague}
            overrides={overrides}
            onOverrides={setOverrides}
            audit={audit}
            onAudit={(line) => setAudit((prev) => [...prev, line])}
            barsLabel="BTCUSD 4h"
          />
        ) : null}
        {tab === "chat" ? (
          <ChatView
            quotes={quotes}
            symbols={symbols}
            bars={bars}
            barsMeta={{ symbol: "BTCUSD", interval: "4h" }}
            league={league}
            selectedSymbol={selectedSymbol}
            book={book}
          />
        ) : null}
        {tab === "autopilot" ? (
          <AutopilotView
            quotes={quotes}
            running={autoOn}
            onToggle={toggleAutopilot}
            log={autoLog}
            countdown={countdown}
            lastLeague={lastLeagueNote}
          />
        ) : null}
        {tab === "minis" ? (
          <MiniPanels quotes={quotes} symbol={selectedSymbol} book={book} league={league} bindings={bindings} />
        ) : null}
        {tab === "hiseod" ? <HistoricalEodPanel /> : null}
        {tab === "sources" ? <DataSources /> : null}
      </div>
    </section>
  );
}
