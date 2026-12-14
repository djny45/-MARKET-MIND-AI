/** One normalized contract shared by every terminal panel. */
export type LoadState = "loading" | "ready" | "empty" | "error";

export type NormalizedQuote = {
  symbol: string;
  name: string;
  marketGroup: string;
  last: number | null;
  changePct: number | null;
  status: "LIVE" | "DELAYED" | "HISTORICAL" | "UNAVAILABLE";
  source: string | null;
  eventAt: string | null;
  retrievedAt: string | null;
};

export type NormalizedBar = {
  time: number; // UNIX seconds, for Lightweight Charts
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source: string;
};

export type NormalizedSkill = {
  id: string;
  name: string;
  domain: string;
  description: string;
  mode: string;
  available: boolean;
};

export type NormalizedSignal = {
  id: number;
  symbol: string;
  market: string;
  direction: "bullish" | "bearish" | "neutral";
  confidence: number;
  timeframe: string;
  rationale: string;
  entry: number | null;
  target: number | null;
  stop: number | null;
  createdAt: string;
  source: string;
  label: string;
};

export type NormalizedHealth = {
  ok: boolean;
  dataOrigin: string | null;
  database: string | null;
};

export type PanelPayload<T> = {
  state: LoadState;
  data: T;
  detail: string | null;
  updatedAt: string | null;
};

export type FeedStatus = {
  connected: boolean;
  reconnecting: boolean;
  stale: boolean;
  lastFrameAt: number | null;
  detail: string | null;
};
