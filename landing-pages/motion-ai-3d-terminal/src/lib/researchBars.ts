/**
 * Optional, server-side, read-only bridge to operator-attested research bars.
 *
 * This reads only an explicitly configured local SQLite research database.
 * It never writes, logs its path, or exposes database credentials to browsers.
 * An absent database is an explicit unavailable state, not an empty live feed.
 */

import { DatabaseSync } from "node:sqlite";

export type ResearchBar = {
  symbol: string;
  interval: string;
  timestamp: string;
  retrievedAt: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source: string;
  status: string;
};

export type ResearchBarsResult = {
  enabled: boolean;
  available: boolean;
  dataOrigin: "operator-attested-research";
  bars: ResearchBar[];
  asOf: string | null;
  freshnessMinutes: number | null;
  stale: boolean;
  detail: string;
};

const STALE_AFTER_MINUTES = 60;
const APPROVED_SOURCE = "binance-public";

function unavailable(enabled: boolean, detail: string): ResearchBarsResult {
  return {
    enabled,
    available: false,
    dataOrigin: "operator-attested-research",
    bars: [],
    asOf: null,
    freshnessMinutes: null,
    stale: false,
    detail,
  };
}

function validTimestamp(value: string): boolean {
  return Number.isFinite(Date.parse(value));
}

/**
 * Return a homogeneous, provenance-safe series. Mixed, synthetic, delayed,
 * historical, malformed, or stale rows are never relabelled as live.
 */
export function readResearchBars(symbols: string[]): ResearchBarsResult {
  const path = process.env.MARKET_MIND_RESEARCH_DB?.trim();
  if (!path) {
    return unavailable(false, "MARKET_MIND_RESEARCH_DB is not set; research bars unavailable.");
  }
  const normalizedSymbols = [...new Set(symbols.map((item) => item.trim().toUpperCase()))]
    .filter((item) => /^[A-Z0-9/]{3,20}$/.test(item))
    .slice(0, 12);
  if (normalizedSymbols.length === 0) {
    return unavailable(true, "No valid symbols requested.");
  }

  let db: DatabaseSync | null = null;
  try {
    db = new DatabaseSync(path, { readOnly: true });
    const placeholders = normalizedSymbols.map(() => "?").join(", ");
    const rows = db.prepare(
      `SELECT symbol, interval, open, high, low, close, volume, timestamp, retrieved_at, source, status
       FROM market_bars
       WHERE source = ? AND status = 'live' AND symbol IN (${placeholders})
       ORDER BY symbol ASC, interval ASC, timestamp DESC`,
    ).all(APPROVED_SOURCE, ...normalizedSymbols) as {
      symbol: string;
      interval: string;
      timestamp: string;
      retrieved_at: string;
      open: number;
      high: number;
      low: number;
      close: number;
      volume: number;
      source: string;
      status: string;
    }[];

    const now = Date.now();
    const bars: ResearchBar[] = [];
    for (const row of rows) {
      const values = [row.open, row.high, row.low, row.close, row.volume].map(Number);
      const [open, high, low, close, volume] = values;
      if (
        row.source !== APPROVED_SOURCE ||
        row.status !== "live" ||
        !["15m"].includes(row.interval) ||
        !validTimestamp(row.timestamp) ||
        !validTimestamp(row.retrieved_at) ||
        !values.every(Number.isFinite) ||
        low <= 0 ||
        high < Math.max(open, low, close) ||
        low > Math.min(open, high, close) ||
        volume < 0
      ) continue;
      const ageMinutes = (now - Date.parse(row.retrieved_at)) / 60_000;
      const barLagMinutes = (Date.parse(row.retrieved_at) - Date.parse(row.timestamp)) / 60_000;
      if (ageMinutes < -2 || ageMinutes > STALE_AFTER_MINUTES || barLagMinutes < -2 || barLagMinutes > STALE_AFTER_MINUTES) continue;
      bars.push({
        symbol: row.symbol,
        interval: row.interval,
        timestamp: row.timestamp,
        retrievedAt: row.retrieved_at,
        open, high, low, close, volume,
        source: row.source,
        status: row.status,
      });
    }

    if (bars.length === 0) {
      return unavailable(true, "No fresh, valid, operator-attested 15m Binance research bars found.");
    }

    const bySeries = new Map<string, ResearchBar[]>();
    for (const bar of bars) {
      const key = `${bar.symbol}:${bar.interval}`;
      const series = bySeries.get(key) ?? [];
      series.push(bar);
      bySeries.set(key, series);
    }
    const selected = [...bySeries.values()].flatMap((series) =>
      series.sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp)).slice(-500)
    ).sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
    const newest = selected.reduce((latest, bar) =>
      Date.parse(bar.retrievedAt) > Date.parse(latest.retrievedAt) ? bar : latest
    );
    const freshnessMinutes = Math.max(
      0,
      Math.round((Date.parse(newest.retrievedAt) - Date.parse(newest.timestamp)) / 60_000),
    );
    return {
      enabled: true,
      available: true,
      dataOrigin: "operator-attested-research",
      bars: selected,
      asOf: newest.retrievedAt,
      freshnessMinutes,
      stale: false,
      detail: "Fresh operator-attested Binance public 15m research bars. Not licensed real-time or execution-grade data.",
    };
  } catch {
    return unavailable(true, "Research bar database could not be read or did not match the expected schema.");
  } finally {
    db?.close();
  }
}
