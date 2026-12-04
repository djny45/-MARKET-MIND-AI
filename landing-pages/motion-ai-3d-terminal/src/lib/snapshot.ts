import { isDatabaseConfigured, withDatabaseTimeout } from "@/db";
import { getSnapshot } from "./engine";
import type { MarketSnapshot } from "./types";

export type SnapshotResult = {
  snapshot: MarketSnapshot;
  unavailable: boolean;
  reason: string | null;
};

const EMPTY_SNAPSHOT: MarketSnapshot = {
  dataOrigin: "provider-unavailable",
  asOf: new Date(0).toISOString(),
  instruments: [],
  sessions: [],
  consensus: [],
  agents: {
    total: 0, active: 0, scanning: 0, debating: 0, idle: 0,
    riskHold: 0, totalSignals: 0, avgLatency: 0, byFocus: [], aggregatePnl: 0,
  },
  signals: [],
  leaderboard: [],
};

function unavailable(reason: string): SnapshotResult {
  return { snapshot: EMPTY_SNAPSHOT, unavailable: true, reason };
}

export async function loadSnapshot(): Promise<SnapshotResult> {
  if (!isDatabaseConfigured()) return unavailable("Market data source is not configured");
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      const snapshot = await withDatabaseTimeout(getSnapshot());
      return { snapshot, unavailable: false, reason: null };
    } catch (error) {
      const detail = error instanceof Error ? error.message.slice(0, 160) : "Database request failed";
      console.warn(`Market snapshot attempt ${attempt} failed:`, detail);
    }
  }
  return unavailable("Market data source is unavailable");
}
