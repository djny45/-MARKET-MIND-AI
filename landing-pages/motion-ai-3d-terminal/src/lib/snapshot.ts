/**
 * Single entry point for verified market observations.
 *
 * The current database engine still contains generated seed and market-advance
 * logic. It is deliberately not called here. This route remains unavailable
 * until the engine has a provider-provenance-backed read path.
 */

import type { MarketSnapshot } from "./types";

export type SnapshotResult = {
  snapshot: MarketSnapshot;
  available: false;
  reason: string;
};

export function unavailableSnapshot(): MarketSnapshot {
  return {
    dataOrigin: "unavailable",
    asOf: new Date().toISOString(),
    instruments: [],
    sessions: [],
    consensus: [],
    agents: {
      total: 0,
      active: 0,
      scanning: 0,
      debating: 0,
      idle: 0,
      riskHold: 0,
      totalSignals: 0,
      avgLatency: 0,
      byFocus: [],
      aggregatePnl: null,
    },
    signals: [],
    leaderboard: [],
  };
}

export async function loadSnapshot(): Promise<SnapshotResult> {
  return {
    snapshot: unavailableSnapshot(),
    available: false,
    reason: "provider-validated market observations are not connected",
  };
}
