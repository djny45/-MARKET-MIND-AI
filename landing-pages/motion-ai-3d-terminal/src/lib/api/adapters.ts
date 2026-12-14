/** Adapters: all upstream shapes -> lib/api/types.ts. No fabricated values. */
import type { NormalizedBar, NormalizedHealth, NormalizedQuote, NormalizedSkill } from "./types";
import type { WsFrame } from "../ws";

function finite(value: unknown): number | null {
  const n = typeof value === "string" ? Number(value) : value;
  return typeof n === "number" && Number.isFinite(n) ? n : null;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

function statusOf(value: unknown): NormalizedQuote["status"] {
  const s = String(value ?? "").toUpperCase();
  if (s === "LIVE" || s === "DELAYED" || s === "HISTORICAL") return s;
  return "UNAVAILABLE";
}

/** /api/five-market payload -> quotes (skips non-object quote rows). */
export function normalizeQuotes(payload: unknown): NormalizedQuote[] {
  const markets = (payload as { markets?: unknown })?.markets;
  if (!Array.isArray(markets)) return [];
  const out: NormalizedQuote[] = [];
  for (const market of markets) {
    const group = market as { market_group?: unknown; quotes?: unknown };
    const quotes = Array.isArray(group.quotes) ? group.quotes : [];
    for (const row of quotes) {
      const q = row as Record<string, unknown>;
      const symbol = text(q.symbol) ?? text(q.provider_symbol);
      if (!symbol) continue;
      const last = finite(q.last ?? q.price ?? q.close);
      out.push({
        symbol,
        name: text(q.name) ?? symbol,
        marketGroup: text(group.market_group) ?? "unknown",
        last,
        changePct: finite(q.change_pct),
        status: statusOf(q.status),
        source: text(q.source),
        eventAt: text(q.event_at ?? q.timestamp),
        retrievedAt: text(q.retrieved_at),
      });
    }
  }
  return out;
}

/** Direct-provider bars or D1 research bars -> chart bars. */
export function normalizeBars(payload: unknown, symbol: string): NormalizedBar[] {
  const rows = (payload as { bars?: unknown })?.bars;
  if (!Array.isArray(rows)) return [];
  const bars: NormalizedBar[] = [];
  for (const row of rows) {
    const r = row as Record<string, unknown>;
    if (symbol && text(r.symbol) && text(r.symbol) !== symbol) continue;
    const timestamp = text(r.timestamp);
    const time = timestamp ? Date.parse(timestamp) / 1000 : finite(r.time);
    const open = finite(r.open);
    const high = finite(r.high);
    const low = finite(r.low);
    const close = finite(r.close);
    if (time === null || open === null || high === null || low === null || close === null) continue;
    if (high < Math.max(open, low, close) || low > Math.min(open, high, close)) continue;
    bars.push({
      time: Math.floor(time),
      open,
      high,
      low,
      close,
      volume: finite(r.volume) ?? 0,
      source: text(r.source) ?? "unknown",
    });
  }
  return bars.sort((a, b) => a.time - b.time);
}

/** Binance public combined ticker frame -> normalized quote (live public data). */
const WS_DISPLAY_SYMBOLS: Record<string, string> = {
  BTCUSDT: "BTCUSD",
  ETHUSDT: "ETHUSD",
  SOLUSDT: "SOLUSD",
  BNBUSDT: "BNBUSD",
};

export function normalizeWsFrame(frame: WsFrame): NormalizedQuote | null {
  const data = frame.data ?? (frame as Record<string, unknown>);
  const providerSymbol = text(data.s);
  if (!providerSymbol) return null;
  const display = WS_DISPLAY_SYMBOLS[providerSymbol];
  if (!display) return null;
  const last = finite(data.c);
  const eventMs = finite(data.E);
  return {
    symbol: display,
    name: providerSymbol.replace("USDT", "/USDT"),
    marketGroup: "crypto",
    last,
    changePct: finite(data.P),
    status: "LIVE",
    source: "binance-public-ws",
    eventAt: eventMs !== null && Number.isFinite(eventMs) ? new Date(eventMs).toISOString() : null,
    retrievedAt: new Date().toISOString(),
  };
}

export function normalizeSkills(payload: unknown): NormalizedSkill[] {
  const rows = (payload as { skills?: unknown })?.skills;
  if (!Array.isArray(rows)) return [];
  return rows
    .filter((row): row is Record<string, unknown> => !!row && typeof row === "object")
    .map((row) => ({
      id: text(row.id) ?? "",
      name: text(row.name) ?? text(row.id) ?? "",
      domain: text(row.domain) ?? "",
      description: text(row.description) ?? "",
      mode: text(row.mode) ?? "catalog_only",
      available: row.available === true || row.available === 1,
    }))
    .filter((skill) => skill.id);
}

export function normalizeHealth(payload: unknown): NormalizedHealth {
  const h = payload as Record<string, unknown> | null;
  return {
    ok: h?.ok === true,
    dataOrigin: text(h?.dataOrigin),
    database: text(h?.database),
  };
}
