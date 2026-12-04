/**
 * Fail-closed market snapshot loader.
 *
 * The terminal must not substitute generated prices, signals or agent activity
 * when its market database is absent or unreachable. The UI receives an empty
 * provider snapshot and can render its research panels independently.
 */

import { isDatabaseConfigured, withDatabaseTimeout } from "@/db";
import { getSnapshot } from "./engine";
import { marketSessions } from "./market";
import type { MarketSnapshot } from "./types";

export type SnapshotResult = {
  snapshot: MarketSnapshot;
  demo: false;
  reason: string | null;
};

const EMPTY_STATS: MarketSnapshot["agents"] = {
  total: 0,
  active: 0,
  scanning: 0,
  debating: 0,
  idle: 0,
  riskHold: 0,
  avgAccuracy: 0,
  totalSignals: 0,
  avgLatency: 0,
  byFocus: [],
  aggregatePnl: 0,
};

function unavailableSnapshot(): MarketSnapshot {
  return {
    dataOrigin: "database-simulated",
    asOf: new Date().toISOString(),
    instruments: [],
    sessions: marketSessions(),
    consensus: [],
    agents: EMPTY_STATS,
    signals: [],
    leaderboard: [],
  };
}

export async function loadSnapshot(): Promise<SnapshotResult> {
  if (!isDatabaseConfigured()) {
    return {
      snapshot: unavailableSnapshot(),
      demo: false,
      reason: "Market database is not configured; provider observations are unavailable.",
    };
  }

  try {
    const snapshot = await withDatabaseTimeout(getSnapshot());
    return { snapshot, demo: false, reason: null };
  } catch (error) {
    const detail = error instanceof Error ? error.message.slice(0, 200) : "unknown error";
    console.warn("Market snapshot unavailable:", detail);
    return {
      snapshot: unavailableSnapshot(),
      demo: false,
      reason: "Market database is unavailable; provider observations are unavailable.",
    };
  }
}
