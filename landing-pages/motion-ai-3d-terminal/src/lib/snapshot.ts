/**
 * Single entry point for market snapshots.
 *
 * Database records are not assumed to be market observations. Until provider-
 * sourced observations are persisted with provenance, the terminal returns an
 * explicit unavailable state rather than manufacturing values.
 */

import { isDatabaseConfigured, withDatabaseTimeout } from "@/db";
import { getSnapshot } from "./engine";
import type { MarketSnapshot } from "./types";

export type SnapshotResult = {
  snapshot: MarketSnapshot;
  available: boolean;
  reason: string | null;
};

const UNAVAILABLE_REASON = "verified market observations are not available";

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
      aggregatePnl: 0,
    },
    signals: [],
    leaderboard: [],
  };
}

/**
 * Load only existing records. Database records with no provider provenance
 * are filtered by the engine's verified-observation query; no seed or
 * simulation path is called.
 */
export async function loadSnapshot(): Promise<SnapshotResult> {
  if (!isDatabaseConfigured()) {
    return { snapshot: unavailableSnapshot(), available: false, reason: UNAVAILABLE_REASON };
  }

  try {
    const snapshot = await withDatabaseTimeout(getSnapshot());
    const available = snapshot.instruments.length > 0;
    return {
      snapshot: available ? snapshot : unavailableSnapshot(),
      available,
      reason: available ? null : UNAVAILABLE_REASON,
    };
  } catch (error) {
    const detail = error instanceof Error ? error.message.slice(0, 200) : "unknown error";
    console.warn("market snapshot unavailable:", detail);
    return { snapshot: unavailableSnapshot(), available: false, reason: UNAVAILABLE_REASON };
  }
}
