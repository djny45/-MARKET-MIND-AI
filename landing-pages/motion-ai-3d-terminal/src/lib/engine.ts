import { and, desc, eq, ilike, or, sql } from "drizzle-orm";
import { db } from "@/db";
import { agents } from "@/db/schema";

import {
  isMarketKey,
  marketSessions,
  MARKETS,
  type MarketKey,
} from "./market";
import type {
  AgentStats,
  AgentStatus,
  AgentView,
  ConsensusView,
  MarketSnapshot,
  SignalView,
} from "./types";

const globalForEngine = globalThis as typeof globalThis & {
  __synodSeedPromise?: Promise<void>;
  __synodLastPrune?: number;
};

const AGENT_STATUSES: AgentStatus[] = ["active", "scanning", "debating", "idle", "risk-hold"];

const EMPTY_STATS: AgentStats = {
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
};

export async function getSnapshot(): Promise<MarketSnapshot> {
  // Existing DB rows are not evidence of external-provider provenance.
  // Return an empty provider-origin snapshot until ingestion writes validated observations.
  return {
    dataOrigin: "provider-unavailable",
    asOf: new Date(0).toISOString(),
    instruments: [],
    sessions: [],
    consensus: [],
    agents: EMPTY_STATS,
    signals: [],
    leaderboard: [],
  };
}


export type AgentQuery = {
  q?: string;
  focus?: string;
  status?: string;
  sort?: string;
  page?: number;
  perPage?: number;
};
