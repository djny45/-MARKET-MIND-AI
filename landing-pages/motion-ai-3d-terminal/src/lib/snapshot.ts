/**
 * Market snapshot provider gate.
 *
 * The former local engine produces simulated market data. It is deliberately
 * not called by the terminal until a verified provider-backed snapshot
 * service is connected. Keep the shell renderable with an empty, explicit
 * unavailable snapshot; never substitute synthetic prices or signals.
 */
import { marketSessions } from "./market";
import type { MarketSnapshot } from "./types";

export type SnapshotResult = {
  snapshot: MarketSnapshot;
  demo: boolean;
  reason: string | null;
};

export async function loadSnapshot(): Promise<SnapshotResult> {
  return {
    snapshot: {
      dataOrigin: "demo-synthetic",
      asOf: new Date().toISOString(),
      instruments: [],
      sessions: marketSessions(),
      consensus: [],
      agents: {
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
      },
      signals: [],
      leaderboard: [],
    },
    demo: true,
    reason: "No verified provider-backed market snapshot service is connected.",
  };
}
