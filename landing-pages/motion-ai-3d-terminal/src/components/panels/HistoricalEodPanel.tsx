"use client";

import { useCallback, useState } from "react";
import { DEFAULT_COSTS, runBacktest, type BacktestBar, type BacktestResult } from "@/lib/backtest";

type SymbolCoverage = {
  symbol: string;
  source: string;
  fallback_used: boolean;
  primary_error: string | null;
  coverage: {
    first_date: string | null;
    last_date: string | null;
    bar_count: number;
    missing_calendar_dates_count: number;
    corporate_actions_count: number;
    prices_adjusted: boolean;
    sessions_unknown: boolean;
  };
  validation: {
    valid: boolean;
    ohlcv_issue_count: number;
    volume_issue_count: number;
    duplicate_dates_removed: number;
    warnings: string[];
  };
  storage: { stored: number; storage: string; detail: string | null };
  retrieved_at: string;
  bars?: BacktestBar[];
};

type HistoryResponse = {
  symbols: SymbolCoverage[];
  unavailable_symbols: string[];
  stored_total: number;
  interval: string;
  retrieved_at: string;
};

function BacktestPanel({ bars, label }: { bars: BacktestBar[]; label: string }) {
  const [result, setResult] = useState<BacktestResult | null>(null);
  const run = useCallback(() => {
    setResult(runBacktest(bars, { family: "trend_sma", fast: 20, slow: 50 }, DEFAULT_COSTS, "both"));
  }, [bars]);
  return (
    <div className="mt-2 border-t border-line/50 pt-2">
      <div className="flex items-center gap-2 font-mono text-[9px]">
        <span className="text-muted">{label}</span>
        <button type="button" className="text-aqua hover:underline" onClick={run}>
          RUN BACKTEST
        </button>
      </div>
      {result ? (
        <div className="mt-1 font-mono text-[9px] tabular-nums">
          <div>
            bars {result.barsConsumed} · trades {result.tradeCount} · return {result.totalReturnPct.toFixed(2)}% · drawdown{" "}
            {result.maxDrawdownPct.toFixed(2)}%
          </div>
          <div className="text-muted">
            BACKTEST · HYPOTHETICAL · VERIFIED BARS · FEES 2BPS/SLIPPAGE 1BP · NOT A RECOMMENDATION
          </div>
        </div>
      ) : (
        <p className="m-0 font-mono text-[9px] text-muted">No run yet.</p>
      )}
    </div>
  );
}

export function HistoricalEodPanel() {
  const [symbols, setSymbols] = useState("RELIANCE,TCS");
  const [from, setFrom] = useState("2024-01-01");
  const [to, setTo] = useState("2024-12-31");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<HistoryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    const query = new URLSearchParams({
      symbols: symbols,
      start: from,
      end: to,
      fallback: "1",
    });
    fetch(`/api/market-history/tejhq?${query.toString()}`, { cache: "no-store" })
      .then((response) => response.json().then((payload) => ({ response, payload })))
      .then(({ response, payload }) => {
        if (!response.ok) throw new Error(payload?.detail ?? `HTTP ${response.status}`);
        setResult(payload as HistoryResponse);
      })
      .catch((caught) => setError(caught instanceof Error ? caught.message : "request failed"))
      .finally(() => setLoading(false));
  }, [symbols, from, to]);

  return (
    <div className="border border-line/60 p-2">
      <div className="flex flex-wrap items-center gap-1 font-mono text-[9px]">
        <input
          value={symbols}
          onChange={(event) => setSymbols(event.target.value.toUpperCase())}
          placeholder="SYMBOLS,COMMA,SEPARATED"
          className="w-56 rounded-sm border border-line/60 bg-transparent px-1 py-0.5 text-foreground"
          aria-label="Symbols"
        />
        <input value={from} onChange={(event) => setFrom(event.target.value)} type="date" className="rounded-sm border border-line/60 bg-transparent px-1 py-0.5" aria-label="From" />
        <input value={to} onChange={(event) => setTo(event.target.value)} type="date" className="rounded-sm border border-line/60 bg-transparent px-1 py-0.5" aria-label="To" />
        <button type="button" className="text-aqua hover:underline" onClick={load} disabled={loading}>
          {loading ? "LOADING…" : "LOAD HISTORICAL"}
        </button>
      </div>

      {error ? <p className="m-0 mt-1 font-mono text-[9px] text-rose-300">{error}</p> : null}

      {result ? (
        <div className="mt-2 font-mono text-[9px] tabular-nums">
          {result.symbols.map((entry) => (
            <div key={entry.symbol} className="mb-1 border-t border-line/40 pt-1">
              <div>
                <span className="text-foreground">{entry.symbol}</span>{" "}
                <span className={entry.fallback_used ? "text-amber-300" : "text-aqua"}>
                  {entry.fallback_used ? "FALLBACK · NSE BHAVCOPY" : "TEJHQ"}
                </span>{" "}
                <span className={entry.validation.valid ? "text-muted" : "text-rose-300"}>
                  {entry.validation.valid ? "VALID" : "INVALID"}
                </span>{" "}
                <span className="text-muted">
                  coverage {entry.coverage.first_date ?? "—"} → {entry.coverage.last_date ?? "—"} · bars{" "}
                  {entry.coverage.bar_count} · missing calendar {entry.coverage.missing_calendar_dates_count} · actions{" "}
                  {entry.coverage.corporate_actions_count} · adjusted {entry.coverage.prices_adjusted ? "yes" : "no"} · storage{" "}
                  {entry.storage.storage} ({entry.storage.stored})
                </span>
              </div>
              {entry.primary_error ? <div className="text-muted">primary: {entry.primary_error}</div> : null}
              {entry.validation.warnings.slice(0, 3).map((warning) => (
                <div key={warning} className="text-muted">
                  {warning}
                </div>
              ))}
              <div className="text-muted">retrieved {entry.retrieved_at} · {result.interval} · last update {result.retrieved_at}</div>
              {entry.coverage.bar_count > 0 && entry.bars && entry.bars.length > 0 ? (
                <BacktestPanel label={`${entry.symbol} backtest`} bars={entry.bars} />
              ) : null}
            </div>
          ))}
          {result.unavailable_symbols.length > 0 ? (
            <div className="text-rose-300">unavailable: {result.unavailable_symbols.join(", ")}</div>
          ) : null}
          <div className="mt-1 text-muted">
            HISTORICAL EOD · RESEARCH ONLY · NOT LIVE QUOTES · NO EXECUTION · provenance: {result.retrieved_at}
          </div>
        </div>
      ) : (
        <p className="m-0 mt-1 font-mono text-[9px] text-muted">Load a symbol range to see TejHQ coverage, validation and storage status.</p>
      )}
    </div>
  );
}