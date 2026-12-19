/**
 * Agent council research chat — intent parser + deterministic response
 * builders (pure functions, no LLM, no external calls).
 *
 * Every answer is a template computed from verified data passed in by the
 * caller (five-market quotes, research bars, public L2 book). When the
 * data does not answer the question, the honest answer is "no verified
 * data for that" — nothing is ever invented. Every message carries a
 * provenance footer describing exactly what fed it.
 */
import type { FiveMarketQuote } from "./quoteState";
import { backtestProvenance, type BacktestResult } from "./backtest";

export type CouncilIntent =
  | { kind: "price"; symbol: string | null }
  | { kind: "backtest"; symbol: string | null; agentRef: string | null }
  | { kind: "heatmap" }
  | { kind: "book"; symbol: string | null }
  | { kind: "tools" }
  | { kind: "help" }
  | { kind: "unknown" };

export type CouncilMessage = {
  /** The deterministic answer body. */
  text: string;
  /** Mandatory provenance footer — every message shows where its data came from. */
  provenance: string;
};

const KNOWN_AGENT_REF = /worker_\d{1,3}/i;

/** Strictly scope assistant conversation to markets and trading research. */
export function isTradingRelated(text: string): boolean {
  const value = text.trim().toLowerCase();
  if (!value) return false;
  return /\\b(price|quote|market|trading|trade|chart|candle|ohlc|volume|volatility|liquidity|order.?book|footprint|heatmap|bid|ask|spread|depth|trend|support|resistance|breakout|pullback|momentum|rsi|macd|ema|sma|vwap|atr|bollinger|fibonacci|indicator|strategy|backtest|risk|drawdown|position sizing|stop.?loss|take.?profit|crypto|bitcoin|ethereum|forex|equity|stock|share|index|gold|silver|oil|nifty|sensex|btc|eth|sol|bnb|worker_\\d{1,3}|skill|methodology|method|help)\\b/i.test(value);
}

/**
 * Parse a free-text question into a supported intent. `knownSymbols` are
 * the symbols the caller actually has verified data for (uppercase). The
 * first known symbol mentioned wins; an unknown uppercase token never
 * fabricates a symbol.
 */
export function parseCouncilIntent(text: string, knownSymbols: string[]): CouncilIntent {
  const lower = text.toLowerCase();
  const trimmed = lower.trim();

  if (!trimmed) return { kind: "unknown" };
  if (trimmed === "?" || trimmed === "help" || trimmed.includes("what can you")) {
    return { kind: "help" };
  }

  const symbols = [...knownSymbols].sort((a, b) => b.length - a.length);
  let symbol: string | null = null;
  for (const candidate of symbols) {
    if (new RegExp(`(^|[^a-z0-9])${candidate.toLowerCase()}([^a-z0-9]|$)`).test(lower)) {
      symbol = candidate;
      break;
    }
  }
  const agentRef = KNOWN_AGENT_REF.test(lower) ? (lower.match(KNOWN_AGENT_REF) ?? [""])[0].toLowerCase() : null;

  // The tools/methods intent wins over the generic backtest intent when the
  // question is explicitly about methodology/skills ("what methodology is
  // behind the backtest" asks what the desk uses, not for a replay).
  if (/(\btools?\b|\bskills?\b|methodolog|\bmethods?\b)/.test(lower)) {
    return { kind: "tools" };
  }
  if (/(backtest|replay|strateg|performance|league)/.test(lower)) {
    return { kind: "backtest", symbol, agentRef };
  }
  if (/(book|spread|depth|l2|\bbid\b|\bask\b)/.test(lower)) {
    return { kind: "book", symbol };
  }
  if (/(heatmap|top mover|movers|breadth|market summary|who.*mov)/.test(lower)) {
    return { kind: "heatmap" };
  }
  if (/(price|quote|how much|trading at|last|\bchange\b|up|down|trend)/.test(lower) || symbol !== null) {
    return { kind: "price", symbol };
  }
  return { kind: "unknown" };
}

function formatUtc(iso: string | null | undefined): string {
  if (!iso) return "unknown time";
  const parsed = Date.parse(iso);
  if (!Number.isFinite(parsed)) return "unknown time";
  return new Date(parsed).toISOString().slice(11, 19) + " UTC";
}

/** Signed percentage for display: ASCII + for gains, U+2212 − for losses. */
function formatSignedPct(value: number, decimals = 2): string {
  return `${value < 0 ? "−" : "+"}${Math.abs(value).toFixed(decimals)}%`;
}

const NO_DATA: CouncilMessage = {
  text: "No verified data answers that. I only quote verified feeds — five-market quotes, research bars and the public L2 book — and I will not invent an answer.",
  provenance: "no verified data — answer withheld",
};

/** Price/quote answer computed from one verified five-market quote. */
export function buildPriceResponse(quote: FiveMarketQuote | null, symbol: string | null): CouncilMessage {
  if (!quote || quote.status === "UNAVAILABLE" || quote.last === null) {
    return {
      text: `No verified quote for ${symbol ?? "that instrument"} right now. I show nothing rather than an estimate.`,
      provenance: "no verified data — answer withheld",
    };
  }
  const pct = quote.change_pct;
  const pctText = pct === null ? "change unknown" : `${formatSignedPct(pct)} on the day`;
  return {
    text: `${quote.symbol}: last ${quote.last.toLocaleString(undefined, { maximumFractionDigits: 2 })}, ${pctText}, source ${quote.source ?? "unknown"}, retrieved ${formatUtc(quote.retrieved_at)}${quote.status === "LIVE" ? "" : ` (${quote.status.toLowerCase()})`}.`,
    provenance: `verified five-market quote · source ${quote.source ?? "unknown"} · retrieved ${formatUtc(quote.retrieved_at)}`,
  };
}

/** Book summary from the public L2 feed (spread / mid / visible depth). */
export function buildBookSummary(
  book: { spread: number | null; mid: number | null; bids: Array<{ quantity: number }>; asks: Array<{ quantity: number }>; source?: string | null } | null,
  symbol: string,
): CouncilMessage {
  if (!book || book.spread === null || book.mid === null || (book.bids.length === 0 && book.asks.length === 0)) {
    return {
      text: `No verified L2 book for ${symbol} right now. Nothing shown rather than estimated depth.`,
      provenance: "no verified data — answer withheld",
    };
  }
  const bidDepth = book.bids.reduce((acc, level) => acc + level.quantity, 0);
  const askDepth = book.asks.reduce((acc, level) => acc + level.quantity, 0);
  return {
    text: `${symbol} book: spread ${book.spread}, mid ${book.mid.toLocaleString(undefined, { maximumFractionDigits: 2 })}, visible bid depth ${bidDepth.toFixed(4)} vs ask depth ${askDepth.toFixed(4)} across top ${book.bids.length}x${book.asks.length} levels, source ${book.source ?? "binance-public-l2"}.`,
    provenance: `public L2 depth · ${book.source ?? "binance-public-l2"} · descriptive research only`,
  };
}

/** Heatmap / top-movers summary over the verified five-market quotes. */
export function buildHeatmapSummary(quotes: FiveMarketQuote[]): CouncilMessage {
  const usable = quotes.filter((quote) => quote.status !== "UNAVAILABLE" && quote.last !== null && quote.change_pct !== null);
  if (usable.length === 0) {
    return {
      text: "No verified quotes for a heatmap right now. Nothing shown rather than estimated moves.",
      provenance: "no verified data — answer withheld",
    };
  }
  const top = [...usable]
    .sort((a, b) => Math.abs(b.change_pct ?? 0) - Math.abs(a.change_pct ?? 0))
    .slice(0, 3);
  const summary = top
    .map((quote) => `${quote.symbol} ${formatSignedPct(quote.change_pct ?? 0)}`)
    .join(", ");
  const newest = usable.reduce(
    (current, quote) => (Date.parse(quote.retrieved_at ?? "") > Date.parse(current.retrieved_at ?? "") ? quote : current),
    usable[0]!,
  );
  return {
    text: `Top movers across ${usable.length} verified quotes: ${summary}. Positive breadth ${usable.filter((q) => (q.change_pct ?? 0) > 0).length} vs negative ${usable.filter((q) => (q.change_pct ?? 0) < 0).length}.`,
    provenance: `verified five-market quotes · ${usable.length} usable · newest retrieved ${formatUtc(newest.retrieved_at)}`,
  };
}

/** Backtest summary for one deterministic strategy replay. */
export function buildBacktestSummary(
  symbol: string,
  interval: string,
  strategyLabel: string,
  result: BacktestResult,
  agentLabel: string | null,
): CouncilMessage {
  const who = agentLabel ? `${agentLabel} strategy ${strategyLabel}` : `strategy ${strategyLabel}`;
  const sign = result.totalReturnPct < 0 ? "−" : "+";
  const dd = result.maxDrawdownPct === 0 ? "0.0%" : `−${result.maxDrawdownPct.toFixed(1)}%`;
  return {
    text: `${who} on ${symbol} ${interval} replayed ${result.barsConsumed} bars: return ${sign}${Math.abs(result.totalReturnPct).toFixed(1)}%, max DD ${dd}, win rate ${result.winRatePct.toFixed(0)}%, ${result.trades.length} trades, hypothetical.`,
    provenance: `${backtestProvenance(result.costs)} · window ${result.barsConsumed}×${interval}`,
  };
}

/** Council answer: the top-3 league members, one deterministic line each. */
export function buildCouncilSummary(
  top3: Array<{ callsign: string; codename: string; strategyLabel: string; returnPct: number }>,
  symbol: string,
  interval: string,
): CouncilMessage {
  if (top3.length === 0) {
    return {
      text: "The council has no league results yet — run the full league on the supervisor desk first. I will not guess rankings.",
      provenance: "no league results — answer withheld",
    };
  }
  const lines = top3.map(
    (row) => `${row.callsign} (${row.codename}, ${row.strategyLabel}): ${row.returnPct < 0 ? "−" : "+"}${Math.abs(row.returnPct).toFixed(1)}%`,
  );
  return {
    text: `Council of the current top-${top3.length} by league on ${symbol} ${interval}: ${lines.join(" · ")}. All figures are hypothetical backtest replays.`,
    provenance: `backtest · hypothetical · verified bars · league top-${top3.length} · window ${symbol} ${interval}`,
  };
}

export function buildHelp(): CouncilMessage {
  return {
    text: [
      "I answer from verified data only. Try:",
      "  price BTCUSD          — latest verified quote",
      "  backtest worker_007   — that agent's deterministic strategy replay",
      "  heatmap               — top movers across verified quotes",
      "  book ETHUSD            — public L2 spread/depth",
      "  tools                  — research methodologies the desk uses",
      "  help                   — this list",
      "Anything I cannot answer from verified feeds gets an explicit no-data reply.",
    ].join("\n"),
    provenance: "deterministic templates · no LLM · verified feeds only",
  };
}

/**
 * Tools/methods answer: deterministic summary of the open-source-derived
 * playbooks the desk's strategies implement, with upstream links only when
 * the live skill catalog provides them. Never claims to run upstream
 * projects — these are derived methodologies, research-only.
 */
export function buildToolsResponse(methodsText: string): CouncilMessage {
  return {
    text: `${methodsText}. These are methodology playbooks derived from open-source projects — the terminal implements their research discipline, it does not run the upstream projects themselves.`,
    provenance: "skill catalog · derived methodology · research-only",
  };
}

export function buildUnknownResponse(): CouncilMessage {
  return NO_DATA;
}

/** Price intent resolver over the full verified quote set. */
export function findQuote(quotes: FiveMarketQuote[], symbol: string | null): FiveMarketQuote | null {
  if (!symbol) return null;
  const upper = symbol.toUpperCase();
  return quotes.find((quote) => quote.symbol.toUpperCase() === upper) ?? null;
}
