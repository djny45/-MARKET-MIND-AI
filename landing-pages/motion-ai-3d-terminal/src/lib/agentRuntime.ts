/**
 * Derived live agent runtime (client-side, honest provenance).
 *
 * The 550 registered profiles are deterministic templates over one shared
 * core: they have no execution records, no measured accuracy, no P&L. This
 * module derives a *live view* of those templates from the only real data
 * the terminal holds — the verified five-market provider quotes
 * (quoteState.ts). Every field it produces is either directly observed
 * (quote freshness, session signals actually seen this session) or null.
 *
 * Derivation rules (pure functions of real inputs only):
 * - focus binding: each agent's `focus` maps to the quote feed(s) it
 *   watches; `macro` binds to every verified quote.
 * - status precedence (deterministic):
 *     1. no verified quote in its focus        -> "risk-hold" (feed unavailable)
 *     2. focus market session closed            -> "idle"
 *     3. a verified focus quote |change_pct| >= 1.0 -> "debating" (real big move)
 *     4. newest verified focus quote retrieved within 30s -> "active"
 *     5. otherwise (feed connected, awaiting tick)      -> "scanning"
 * - latencyMs: now minus retrieved_at of the newest verified focus quote,
 *   clamped to [0, 600000]; null when the focus feed has no verified quote.
 * - signalsCount: threshold-cross events actually observed this browser
 *   session (see deriveThresholdCrosses); 0 initially, never invented.
 * - accuracy / pnl stay null: nothing here measures performance.
 * - provenance is stamped "derived: verified quotes".
 */
import type { AgentView } from "./types";
import type { MarketKey } from "./market";
import { marketSessionFor } from "./market";
import { hasValidProvenance, type FiveMarketQuote } from "./quoteState";

export const RECENT_TICK_MS = 30_000;
export const LATENCY_CLAMP_MS = 600_000;
export const SIGNAL_THRESHOLD_PCT = 1.0;

/** Focus -> quote feed binding (mirrors quoteState group/symbol mapping). */
export function focusQuotes(focus: MarketKey | "macro", quotes: FiveMarketQuote[]): FiveMarketQuote[] {
  const verified = quotes.filter(hasValidProvenance);
  if (focus === "macro") return verified;
  if (focus === "gold") return verified.filter((q) => q.market_group === "commodities" && q.symbol === "XAUUSD");
  return verified.filter((q) => q.market_group === focus);
}

function newestRetrievedAt(quotes: FiveMarketQuote[]): number | null {
  let newest: number | null = null;
  for (const quote of quotes) {
    const at = Date.parse(quote.retrieved_at ?? "");
    if (Number.isFinite(at) && (newest === null || at > newest)) newest = at;
  }
  return newest;
}

/**
 * Map the 550 template profiles to derived live views. Pure: same inputs ->
 * same outputs. `now` is epoch ms; `sessionSignals` carries the per-agent
 * threshold-cross counts actually observed this session (agent id -> count).
 */
export function deriveAgentViews(
  templates: AgentView[],
  quotes: FiveMarketQuote[],
  now: number,
  sessionSignals: Map<number, number>,
): AgentView[] {
  return templates.map((agent) => {
    const bound = focusQuotes(agent.focus, quotes);
    const newest = newestRetrievedAt(bound);
    const latencyMs =
      newest === null
        ? null
        : Math.max(0, Math.min(LATENCY_CLAMP_MS, now - newest));

    let status: AgentView["status"];
    if (bound.length === 0) {
      status = "risk-hold";
    } else if (agent.focus !== "macro" && marketSessionFor(agent.focus, new Date(now)).status === "closed") {
      status = "idle";
    } else if (bound.some((q) => Math.abs(q.change_pct ?? 0) >= SIGNAL_THRESHOLD_PCT)) {
      status = "debating";
    } else if (newest !== null && now - newest <= RECENT_TICK_MS) {
      status = "active";
    } else {
      status = "scanning";
    }

    return {
      ...agent,
      status,
      accuracy: null,
      pnl: null,
      signalsCount: sessionSignals.get(agent.id) ?? 0,
      latencyMs,
      provenance: "derived: verified quotes",
    };
  });
}

/** Market keys (focuses) a quote belongs to — macro agents bind to all. */
export function quoteFocuses(quote: FiveMarketQuote): Array<MarketKey | "macro"> {
  if (quote.market_group === "commodities") {
    if (quote.symbol === "XAUUSD") return ["gold", "macro"];
    return ["macro"];
  }
  if (quote.market_group === "us" || quote.market_group === "india" || quote.market_group === "forex" || quote.market_group === "crypto") {
    return [quote.market_group as MarketKey, "macro"];
  }
  return ["macro"];
}

function crossed(prev: number | null, next: number | null): boolean {
  if (prev === null || next === null) return false;
  const upper = (v: number) => v >= SIGNAL_THRESHOLD_PCT;
  const lower = (v: number) => v <= -SIGNAL_THRESHOLD_PCT;
  return upper(prev) !== upper(next) || lower(prev) !== lower(next);
}

/**
 * Real threshold-cross detection between two consecutive quote updates:
 * a symbol's change_pct crossing the ±1.0 boundary (either direction)
 * counts as one observed session signal for every focus bound to it.
 * Returns the set of focuses whose bound agents' counts must increment.
 */
export function deriveThresholdCrosses(
  previous: FiveMarketQuote[],
  next: FiveMarketQuote[],
): Set<MarketKey | "macro"> {
  const prevBySymbol = new Map(previous.map((q) => [q.symbol, q.change_pct]));
  const crossedFocuses = new Set<MarketKey | "macro">();
  for (const quote of next) {
    if (!hasValidProvenance(quote)) continue;
    if (crossed(prevBySymbol.get(quote.symbol) ?? null, quote.change_pct)) {
      for (const focus of quoteFocuses(quote)) crossedFocuses.add(focus);
    }
  }
  return crossedFocuses;
}

/** Count increments for each template agent bound to a crossed focus. */
export function sessionSignalIncrements(
  templates: AgentView[],
  crossedFocuses: Set<MarketKey | "macro">,
): Map<number, number> {
  const increments = new Map<number, number>();
  for (const agent of templates) {
    if (crossedFocuses.has(agent.focus)) {
      increments.set(agent.id, (increments.get(agent.id) ?? 0) + 1);
    }
  }
  return increments;
}
