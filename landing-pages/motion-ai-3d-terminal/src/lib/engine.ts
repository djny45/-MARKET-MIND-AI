/**
 * Quarantined market engine.
 *
 * The previous implementation seeded generated instruments, candles, agent
 * profiles and signals, then advanced their values with random updates. Those
 * records are not provider observations. This module intentionally exposes
 * empty/unavailable results until a provenance-validated read pipeline is
 * implemented.
 */

import { unavailableSnapshot } from "./snapshot";
import type { AgentView, ConsensusView, MarketSnapshot, SignalView } from "./types";

export type AgentQuery = {
  q?: string;
  focus?: string;
  status?: string;
  sort?: string;
  page?: number;
  perPage?: number;
};

export async function ensureSeeded(): Promise<void> {
  // No synthetic seed operation is permitted.
}

export async function advanceMarket(): Promise<void> {
  // No generated price, volume, candle, agent or signal updates are permitted.
}

export async function getSnapshot(): Promise<MarketSnapshot> {
  return unavailableSnapshot();
}

export async function listAgents(query: AgentQuery): Promise<{
  items: AgentView[];
  total: number;
  page: number;
  perPage: number;
  totalPages: number;
}> {
  const page = Math.max(1, query.page ?? 1);
  const perPage = Math.min(60, Math.max(1, query.perPage ?? 12));
  return { items: [], total: 0, page, perPage, totalPages: 0 };
}

export async function getAgentDetail(_id: number): Promise<null> {
  return null;
}

export async function getRecentSignals(_limit = 16): Promise<SignalView[]> {
  return [];
}

export async function generateSignals(_count: number): Promise<SignalView[]> {
  return [];
}

export async function runSwarmScan(_count = 4): Promise<{
  signals: SignalView[];
  consensus: ConsensusView[];
}> {
  return { signals: [], consensus: [] };
}
