/**
 * Supervisor desk league: rotation rules + audit lines (pure, research-only).
 *
 * The league ranks the 550 registered template agents by replaying each
 * agent's deterministic strategy (see backtest.ts) over the same verified
 * bar series with the same cost model. "Performance" is always and only a
 * backtest of a deterministic strategy — never live, never real money.
 *
 * Rotation rules (labeled 'roster management · backtest-based'):
 *   - return < 0 AND trades >= 10  -> 'demoted'  (row dimmed, amber pill)
 *   - return < -10%               -> 'suspended' (red pill)
 *   - otherwise                   -> 'active'
 *
 * Demotion changes the research roster only. It does not alter any market
 * position because no execution path exists.
 */
import { runBacktest, strategyForAgent, strategyLabel, workerNumericId, type BacktestBar, type CostModel, DEFAULT_COSTS, type BacktestResult } from "./backtest";

export type RosterStatus = "active" | "demoted" | "suspended";

export type LeagueRow = {
  agentId: number;
  callsign: string;
  codename: string;
  department: string;
  specialty: string;
  family: LeagueRowFamily;
  strategyLabel: string;
  returnPct: number;
  winRatePct: number;
  maxDrawdownPct: number;
  sharpe: number | null;
  trades: number;
  barsConsumed: number;
  symbol: string;
  interval: string;
};

type LeagueRowFamily = ReturnType<typeof strategyForAgent>["family"];

/** Rotation thresholds, exported for tests and UI labels. */
export const DEMOTE_RETURN_PCT = 0;
export const DEMOTE_MIN_TRADES = 10;
export const SUSPEND_RETURN_PCT = -10;

/** Pure rule application on one league row. */
export function rotationStatus(row: Pick<LeagueRow, "returnPct" | "trades">): RosterStatus {
  if (row.returnPct < SUSPEND_RETURN_PCT) return "suspended";
  if (row.returnPct < DEMOTE_RETURN_PCT && row.trades >= DEMOTE_MIN_TRADES) return "demoted";
  return "active";
}

/** League rows must be ranked best-return-first for 'top of league' reading. */
export function sortLeague(rows: LeagueRow[], key: LeagueSortKey = "return", dir: "asc" | "desc" = "desc"): LeagueRow[] {
  const multiplier = dir === "desc" ? -1 : 1;
  const numeric = (value: number | null) => (value === null ? Number.NEGATIVE_INFINITY : value);
  return [...rows].sort((a, b) => {
    switch (key) {
      case "agent":
        return multiplier * a.callsign.localeCompare(b.callsign);
      case "trades":
        return multiplier * (a.trades - b.trades) || multiplier * a.callsign.localeCompare(b.callsign);
      case "winRate":
        return multiplier * (a.winRatePct - b.winRatePct) || multiplier * a.callsign.localeCompare(b.callsign);
      case "drawdown":
        return multiplier * (a.maxDrawdownPct - b.maxDrawdownPct) || multiplier * a.callsign.localeCompare(b.callsign);
      case "sharpe":
        return multiplier * (numeric(a.sharpe) - numeric(b.sharpe)) || multiplier * a.callsign.localeCompare(b.callsign);
      case "return":
      default:
        return multiplier * (a.returnPct - b.returnPct) || multiplier * a.callsign.localeCompare(b.callsign);
    }
  });
}

export type LeagueSortKey = "return" | "trades" | "winRate" | "drawdown" | "sharpe" | "agent";

/**
 * Audit line printed for every roster action, matching the format
 * 'audit: worker_123 demoted @ return −4.2% · backtest window 500×4h · operator manual'.
 * Uses U+2212 minus for display parity with the spec.
 */
export function auditLine(
  row: Pick<LeagueRow, "callsign" | "returnPct" | "barsConsumed" | "interval">,
  action: "demoted" | "suspended" | "reinstated",
  operator: "manual" | "bulk",
): string {
  const sign = row.returnPct < 0 ? "−" : "+";
  const pct = `${sign}${Math.abs(row.returnPct).toFixed(1)}%`;
  return `audit: ${row.callsign} ${action} @ return ${pct} · backtest window ${row.barsConsumed}×${row.interval} · operator ${operator}`;
}

/** One league row from one template worker + its backtest result. Pure. */
export function leagueRowForWorker(
  worker: { id: string; name: string; department: string; specialty: string },
  bars: BacktestBar[],
  interval: string,
  symbol: string,
  costs: CostModel = DEFAULT_COSTS,
): LeagueRow {
  const numericId = workerNumericId(worker.id);
  const params = strategyForAgent(worker, numericId);
  const result: BacktestResult = runBacktest(bars, params, costs, "both");
  return {
    agentId: numericId,
    callsign: worker.id,
    codename: worker.name,
    department: worker.department,
    specialty: worker.specialty,
    family: params.family,
    strategyLabel: strategyLabel(params),
    returnPct: result.totalReturnPct,
    winRatePct: result.winRatePct,
    maxDrawdownPct: result.maxDrawdownPct,
    sharpe: result.sharpe,
    trades: result.tradeCount,
    barsConsumed: result.barsConsumed,
    symbol,
    interval,
  };
}

/** Full deterministic league build (single call; the UI runs it in batches). */
export function buildLeague(
  workers: Array<{ id: string; name: string; department: string; specialty: string }>,
  bars: BacktestBar[],
  interval: string,
  symbol: string,
  costs: CostModel = DEFAULT_COSTS,
): LeagueRow[] {
  return workers.map((worker) => leagueRowForWorker(worker, bars, interval, symbol, costs));
}
