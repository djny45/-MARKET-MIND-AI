import type { MarketKey } from "./market";

export type AgentStatus = "active" | "scanning" | "debating" | "idle" | "risk-hold";

export type InstrumentView = {
  id: number;
  symbol: string;
  name: string;
  market: MarketKey;
  kind: string;
  currency: string;
  unit: string;
  decimals: number;
  price: number;
  prevClose: number;
  dayHigh: number;
  dayLow: number;
  volume: number;
  change: number;
  changePct: number;
  sparkline: number[];
  source: string;
  status: "live" | "delayed" | "historical";
  eventAt: string;
  retrievedAt: string;
};

export type AgentView = {
  id: number;
  codename: string;
  callsign: string;
  role: string;
  focus: MarketKey | "macro";
  model: string;
  status: AgentStatus;
  accuracy: number | null;
  pnl: number | null;
  signalsCount: number;
  latencyMs: number | null;
  hue: number;
  specialty: string;
  generation: number;
};

export type SignalView = {
  id: number;
  symbol: string;
  market: MarketKey;
  direction: "bullish" | "bearish" | "neutral";
  confidence: number;
  timeframe: string;
  rationale: string;
  entry: number;
  target: number;
  stop: number;
  createdAt: string;
  agentId: number;
  codename: string;
  role: string;
  focus: MarketKey | "macro";
  accuracy: number | null;
  status: AgentStatus;
  source: string;
  eventAt: string;
  retrievedAt: string;
};

export type ConsensusView = {
  market: MarketKey;
  label: string;
  bullish: number;
  bearish: number;
  neutral: number;
  count: number;
  score: number;
  bias: "long" | "short" | "neutral";
  leadAgent: string | null;
};

export type AgentStats = {
  total: number;
  active: number;
  scanning: number;
  debating: number;
  idle: number;
  riskHold: number;
  totalSignals: number;
  avgLatency: number;
  byFocus: { focus: string; count: number }[];
  aggregatePnl: number | null;
};

export type DataOrigin = "provider-verified" | "unavailable";

export type MarketSnapshot = {
  dataOrigin: DataOrigin;
  asOf: string;
  instruments: InstrumentView[];
  sessions: {
    market: MarketKey;
    status: "open" | "closed" | "pre" | "post";
    label: string;
    detail: string;
  }[];
  consensus: ConsensusView[];
  agents: AgentStats;
  signals: SignalView[];
  leaderboard: AgentView[];
};
