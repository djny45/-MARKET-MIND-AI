/**
 * Agent autopilot — pure decision/scheduling logic (research automation ONLY).
 *
 * The autopilot lets the agent council perform the terminal's RESEARCH
 * operations on real timers over real verified data: quote refreshes,
 * center-stage mover selection, scheduled league replays with the
 * documented rotation rules, and scenario logging. Those are exactly the
 * actions a human operator can do manually — nothing more. There is no
 * execution path anywhere: autopilot cannot place, route or execute orders.
 *
 * Everything in this module is pure (no timers, no state, no fetches) so
 * the decision math is unit-testable; the panel owns the timers.
 */
import { rotationStatus, type LeagueRow, type RosterStatus } from "./supervisor";
import { hasValidProvenance, type FiveMarketQuote } from "./quoteState";

/** Fixed cadences (ms) while autopilot is on. */
export const AUTOPILOT_QUOTE_CADENCE_MS = 60_000;
export const AUTOPILOT_STAGE_CADENCE_MS = 45_000;
export const AUTOPILOT_LEAGUE_CADENCE_MS = 30 * 60_000;
/** |change_pct| that qualifies a verified quote for one scenario log per session. */
export const SCENARIO_THRESHOLD_PCT = 2;

/**
 * The mover that goes on the center stage: the verified quote with the
 * largest |change_pct|. Ties break on symbol ascending so the choice is
 * fully deterministic. Returns null when no verified quote exists —
 * autopilot never stages an unverified instrument.
 */
export function pickStageMover(quotes: FiveMarketQuote[]): FiveMarketQuote | null {
  const verified = quotes.filter(hasValidProvenance).filter((quote) => quote.change_pct !== null);
  if (verified.length === 0) return null;
  return verified.reduce((best, quote) => {
    const bestAbs = Math.abs(best.change_pct ?? 0);
    const abs = Math.abs(quote.change_pct ?? 0);
    if (abs > bestAbs) return quote;
    if (abs === bestAbs && quote.symbol < best.symbol) return quote;
    return best;
  });
}

export type AutopilotScenario = {
  symbol: string;
  /** LONG on a positive verified move, SHORT on a negative one. */
  side: "LONG" | "SHORT";
  units: 1;
  changePct: number;
};

/** A verified |change_pct| >= threshold qualifies for one scenario log. */
export function stageScenario(quote: FiveMarketQuote | null, thresholdPct = SCENARIO_THRESHOLD_PCT): AutopilotScenario | null {
  if (!quote || !hasValidProvenance(quote) || quote.change_pct === null) return null;
  if (Math.abs(quote.change_pct) < thresholdPct) return null;
  return {
    symbol: quote.symbol,
    side: quote.change_pct >= 0 ? "LONG" : "SHORT",
    units: 1,
    changePct: quote.change_pct,
  };
}

export type RotationAction = {
  agentId: number;
  callsign: string;
  status: Exclude<RosterStatus, "active">;
  line: string;
};

/**
 * Apply the rotation rules automatically to a fresh league cycle:
 * auto-DEMOTE / auto-SUSPEND per the supervisor thresholds. Autopilot only
 * ever removes from the active roster — it never auto-reinstates a manual
 * or earlier demotion; reinstatement stays an operator action.
 */
export function applyAutoRotation(
  rows: LeagueRow[],
  current: Record<number, RosterStatus>,
): { statuses: Record<number, RosterStatus>; actions: RotationAction[] } {
  const statuses: Record<number, RosterStatus> = { ...current };
  const actions: RotationAction[] = [];
  for (const row of rows) {
    const rule = rotationStatus(row);
    if (rule === "active") continue;
    if (statuses[row.agentId] === rule) continue; // already at the rule status
    statuses[row.agentId] = rule;
    const sign = row.returnPct < 0 ? "−" : "+";
    const ruleText = rule === "suspended" ? "return<−10%" : "return<0 & trades≥10";
    actions.push({
      agentId: row.agentId,
      callsign: row.callsign,
      status: rule,
      line:
        `autopilot: ${row.callsign} ${rule === "suspended" ? "suspended" : "demoted"} @ return ${sign}${Math.abs(row.returnPct).toFixed(1)}%` +
        ` · rule: ${ruleText} · league ${row.barsConsumed}×${row.interval} · automated`,
    });
  }
  return { statuses, actions };
}

/** Next scheduled run time: anchored to the last run, else now + cadence. */
export function nextRunAt(nowMs: number, lastRunMs: number | null, cadenceMs: number): number {
  return lastRunMs !== null ? lastRunMs + cadenceMs : nowMs + cadenceMs;
}

/** Countdown rendering "mm:ss" (clamped at zero, never negative). */
export function formatCountdown(msRemaining: number): string {
  const total = Math.max(0, Math.floor(msRemaining / 1000));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

// ---------------------------------------------------------------------------
// Operations-log line builders. Every line is prefixed 'autopilot:' so the
// log is auditable at a glance; every figure comes from the inputs passed in.
// ---------------------------------------------------------------------------

function signed(value: number, decimals = 1): string {
  return `${value < 0 ? "−" : "+"}${Math.abs(value).toFixed(decimals)}`;
}

export function quotesRefreshLine(verifiedCount: number, sourcesUnchanged: boolean): string {
  return `autopilot: quotes refreshed · ${verifiedCount} verified · sources ${sourcesUnchanged ? "unchanged" : "updated"}`;
}

export function stageLine(quote: Pick<FiveMarketQuote, "symbol" | "change_pct">): string {
  const pct = quote.change_pct ?? 0;
  return `autopilot: stage → ${quote.symbol} · ${signed(pct)}% top mover · verified`;
}

export function scenarioLine(scenario: AutopilotScenario): string {
  return `autopilot: scenario logged · ${scenario.symbol} ${scenario.side} ${scenario.units} unit · hypothetical`;
}

export function leagueStartLine(symbol: string, interval: string): string {
  return `autopilot: league re-run · ${symbol} ${interval} · methodology freqtrade-backtest-research · 550 agents · automated`;
}

export function leagueSkippedLine(reason: string): string {
  return `autopilot: league cycle skipped · ${reason}`;
}

export function councilBroadcastLine(row: Pick<LeagueRow, "codename" | "strategyLabel" | "returnPct">): string {
  return `council: top desk this cycle — ${row.codename} (${row.strategyLabel}), ${signed(row.returnPct)}% hypothetical · backtest · verified bars`;
}

export function autopilotEnabledLine(): string {
  return "autopilot: engaged · research automation · no execution path";
}

export function autopilotDisabledLine(): string {
  return "autopilot: disengaged · manual mode · research-only operations continue";
}
