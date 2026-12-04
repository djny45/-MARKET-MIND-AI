import { and, desc, eq, gte, ilike, inArray, or, sql } from "drizzle-orm";
import { db } from "@/db";
import { agentEvents, agents, candles, instruments, signals } from "@/db/schema";
import { generateAgents, RATIONALE_FRAGMENTS, TIMEFRAMES } from "./agents";
import {
  INSTRUMENT_DEFINITIONS,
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
  InstrumentView,
  MarketSnapshot,
  SignalView,
} from "./types";

const globalForEngine = globalThis as typeof globalThis & {
  __synodSeedPromise?: Promise<void>;
  __synodLastAdvance?: number;
  __synodLastCandle?: number;
  __synodLastPrune?: number;
};

const AGENT_STATUSES: AgentStatus[] = ["active", "scanning", "debating", "idle", "risk-hold"];

function gauss(): number {
  let u = 0;
  let v = 0;
  while (u === 0) u = Math.random();
  while (v === 0) v = Math.random();
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
}

function toAgentStatus(value: string): AgentStatus {
  return (AGENT_STATUSES as string[]).includes(value) ? (value as AgentStatus) : "active";
}

function toFocus(value: string): MarketKey | "macro" {
  return isMarketKey(value) ? value : "macro";
}

type AgentRow = typeof agents.$inferSelect;
type InstrumentRow = typeof instruments.$inferSelect;

function toAgentView(row: AgentRow): AgentView {
  return {
    id: row.id,
    codename: row.codename,
    callsign: row.callsign,
    role: row.role,
    focus: toFocus(row.focus),
    model: row.model,
    status: toAgentStatus(row.status),
    accuracy: row.accuracy,
    pnl: row.pnl,
    signalsCount: row.signalsCount,
    latencyMs: row.latencyMs,
    hue: row.hue,
    specialty: row.specialty,
    generation: row.generation,
  };
}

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

/** No fixture generation is permitted in the runtime market-data engine. */
async function seedDatabase(): Promise<void> {
  // Reference metadata is provisioned separately; no market observations are created here.
}

export async function ensureSeeded(): Promise<void> {
  if (!globalForEngine.__synodSeedPromise) {
    globalForEngine.__synodSeedPromise = seedDatabase().catch((error) => {
      globalForEngine.__synodSeedPromise = undefined;
      throw error;
    });
  }
  await globalForEngine.__synodSeedPromise;
}

/** Runtime refresh is owned exclusively by validated provider ingestion. */
export async function advanceMarket(): Promise<void> {
  // No generated prices, candles, volumes, P&L or agent-status evolution.
}

export async function getRecentSignals(limit = 16): Promise<SignalView[]> {
  const rows = await db
    .select({ signal: signals, agent: agents })
    .from(signals)
    .innerJoin(agents, eq(signals.agentId, agents.id))
    .orderBy(desc(signals.createdAt))
    .limit(limit);
  return rows.map(toSignalView);
}

async function createSignals(count: number, marketFilter?: MarketKey): Promise<SignalView[]> {
  const statusFilter = inArray(agents.status, ["active", "scanning", "debating"]);
  const rows = await db
    .select()
    .from(agents)
    .where(
      marketFilter
        ? and(statusFilter, or(eq(agents.focus, marketFilter), eq(agents.focus, "macro")))
        : statusFilter,
    )
    .orderBy(sql`random()`)
    .limit(count);
  if (rows.length === 0) return [];

  const instrumentRows = await db.select().from(instruments);
  const byMarket = new Map<string, InstrumentRow[]>();
  for (const row of instrumentRows) {
    const list = byMarket.get(row.market) ?? [];
    list.push(row);
    byMarket.set(row.market, list);
  }

  const created: SignalView[] = [];

  for (const agent of rows) {
    const focus = marketFilter ?? toFocus(agent.focus);
    const marketPool =
      focus === "macro" ? instrumentRows : (byMarket.get(focus) ?? instrumentRows);
    const instrument = marketPool[Math.floor(Math.random() * marketPool.length)];
    if (!instrument) continue;

    const changePct = ((instrument.price - instrument.prevClose) / instrument.prevClose) * 100;
    const roll = Math.random();
    const bullishBias = changePct > 0 ? 0.12 : -0.12;
    const direction: SignalView["direction"] =
      roll < 0.45 + bullishBias ? "bullish" : roll < 0.82 + bullishBias ? "bearish" : "neutral";
    const confidence = Math.min(98, 52 + Math.round(Math.random() * 44));
    const timeframe = TIMEFRAMES[Math.floor(Math.random() * TIMEFRAMES.length)];
    const marketKey = isMarketKey(instrument.market) ? instrument.market : focus;
    const pool = RATIONALE_FRAGMENTS[focus === "macro" ? "macro" : marketKey];
    const rationale = `${pool[Math.floor(Math.random() * pool.length)]} Focus: ${agent.specialty}.`;
    const spread = 0.0016 + Math.random() * 0.0035;
    const sign = direction === "bearish" ? -1 : direction === "neutral" ? 0 : 1;
    const entry = instrument.price;
    const target = entry * (1 + sign * spread);
    const stop = entry * (1 - sign * spread * 0.55);

    const [inserted] = await db
      .insert(signals)
      .values({
        agentId: agent.id,
        symbol: instrument.symbol,
        market: marketKey,
        direction,
        confidence,
        timeframe,
        rationale,
        entry: Number(entry.toFixed(6)),
        target: Number(target.toFixed(6)),
        stop: Number(stop.toFixed(6)),
      })
      .returning();

    await db
      .update(agents)
      .set({ signalsCount: agent.signalsCount + 1, status: Math.random() > 0.7 ? "scanning" : "active" })
      .where(eq(agents.id, agent.id));

    await db.insert(agentEvents).values({
      agentId: agent.id,
      kind: "signal",
      message: `Published ${direction.toUpperCase()} on ${instrument.symbol} @ ${confidence}% confidence`,
    });

    created.push(
      toSignalView({
        signal: inserted,
        agent: { ...agent, signalsCount: agent.signalsCount + 1 },
      }),
    );
  }

  return created;
}

export async function generateSignals(count: number): Promise<SignalView[]> {
  await ensureSeeded();
  return createSignals(count);
}

function buildConsensus(recent: SignalView[]): ConsensusView[] {
  return MARKETS.map((market) => {
    const relevant = recent.filter((signal) => signal.market === market.key);
    let bullish = 0;
    let bearish = 0;
    let neutral = 0;
    let weighted = 0;
    let lead: SignalView | null = null;

    for (const signal of relevant) {
      const weight = (signal.confidence / 100) * (0.6 + signal.accuracy / 100);
      weighted += signal.direction === "bearish" ? -weight : signal.direction === "neutral" ? 0 : weight;
      if (signal.direction === "bullish") bullish += 1;
      else if (signal.direction === "bearish") bearish += 1;
      else neutral += 1;
      if (!lead || signal.confidence > lead.confidence) lead = signal;
    }

    const score = relevant.length === 0 ? 0 : Math.max(-100, Math.min(100, (weighted / relevant.length) * 100));
    const bias: ConsensusView["bias"] = score > 10 ? "long" : score < -10 ? "short" : "neutral";

    return {
      market: market.key,
      label: market.label,
      bullish,
      bearish,
      neutral,
      count: relevant.length,
      score: Math.round(score),
      bias,
      leadAgent: lead && bias !== "neutral" ? lead.codename : lead?.codename ?? null,
    } satisfies ConsensusView;
  });
}

async function getAgentStats(): Promise<AgentStats> {
  const [row] = await db
    .select({
      total: sql<number>`count(*)::int`,
      active: sql<number>`count(*) filter (where status = 'active')::int`,
      scanning: sql<number>`count(*) filter (where status = 'scanning')::int`,
      debating: sql<number>`count(*) filter (where status = 'debating')::int`,
      idle: sql<number>`count(*) filter (where status = 'idle')::int`,
      riskHold: sql<number>`count(*) filter (where status = 'risk-hold')::int`,
      totalSignals: sql<number>`coalesce(sum(signals_count), 0)::int`,
      avgLatency: sql<number>`coalesce(avg(latency_ms), 0)::float`,
      aggregatePnl: sql<number>`coalesce(sum(pnl), 0)::float`,
    })
    .from(agents);

  const focusRows = await db
    .select({ focus: agents.focus, count: sql<number>`count(*)::int` })
    .from(agents)
    .groupBy(agents.focus);

  if (!row) return EMPTY_STATS;
  return { ...row, byFocus: focusRows };
}

export async function getSnapshot(): Promise<MarketSnapshot> {
  await advanceMarket();

  const [instrumentRows, candleRows, agentStats, initialSignals, leaderboardRows] = await Promise.all([
    db.select().from(instruments),
    db
      .select({
        instrumentId: candles.instrumentId,
        price: candles.price,
        ts: candles.ts,
      })
      .from(candles)
      .where(gte(candles.ts, new Date(Date.now() - 3 * 60 * 60 * 1000)))
      .orderBy(desc(candles.ts))
      .limit(1_200),
    getAgentStats(),
    getRecentSignals(220),
    db.select().from(agents).orderBy(desc(agents.accuracy)).limit(6),
  ]);

  let recentSignals = initialSignals;
  const uncovered = MARKETS.map((market) => market.key).filter(
    (market) => !recentSignals.some((signal) => signal.market === market),
  );
  if (uncovered.length > 0) {
    for (const market of uncovered) {
      await createSignals(3, market);
    }
    recentSignals = await getRecentSignals(220);
  }

  const sparkByInstrument = new Map<number, number[]>();
  for (const candle of candleRows) {
    const list = sparkByInstrument.get(candle.instrumentId) ?? [];
    if (list.length < 56) list.push(candle.price);
    sparkByInstrument.set(candle.instrumentId, list);
  }

  const instrumentViews: InstrumentView[] = instrumentRows
    .map((row) => {
      const change = row.price - row.prevClose;
      const spark = (sparkByInstrument.get(row.id) ?? []).slice().reverse();
      return {
        id: row.id,
        symbol: row.symbol,
        name: row.name,
        market: (isMarketKey(row.market) ? row.market : "gold") as MarketKey,
        kind: row.kind,
        currency: row.currency,
        unit: row.unit,
        decimals: row.decimals,
        price: row.price,
        prevClose: row.prevClose,
        dayHigh: row.dayHigh,
        dayLow: row.dayLow,
        volume: row.volume,
        change,
        changePct: (change / row.prevClose) * 100,
        sparkline: spark.length > 1 ? [...spark, row.price] : [row.prevClose, row.price],
      };
    })
    .sort(
      (a, b) =>
        MARKETS.findIndex((market) => market.key === a.market) -
        MARKETS.findIndex((market) => market.key === b.market),
    );

  return {
    dataOrigin: "database-simulated",
    asOf: new Date().toISOString(),
    instruments: instrumentViews,
    sessions: marketSessions(),
    consensus: buildConsensus(recentSignals),
    agents: agentStats,
    signals: recentSignals.slice(0, 14),
    leaderboard: leaderboardRows.map(toAgentView),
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

export async function listAgents(query: AgentQuery): Promise<{
  items: AgentView[];
  total: number;
  page: number;
  perPage: number;
  totalPages: number;
}> {
  await ensureSeeded();
  const page = Math.max(1, query.page ?? 1);
  const perPage = Math.min(60, Math.max(6, query.perPage ?? 12));

  const filters = [];
  if (query.q && query.q.trim().length > 0) {
    const term = `%${query.q.trim()}%`;
    filters.push(
      or(
        ilike(agents.codename, term),
        ilike(agents.callsign, term),
        ilike(agents.role, term),
        ilike(agents.specialty, term),
        ilike(agents.model, term),
      ),
    );
  }
  if (query.focus && query.focus !== "all" && isMarketKey(query.focus)) {
    filters.push(eq(agents.focus, query.focus));
  }
  if (query.focus === "macro") filters.push(eq(agents.focus, "macro"));
  if (query.status && query.status !== "all" && (AGENT_STATUSES as string[]).includes(query.status)) {
    filters.push(eq(agents.status, query.status));
  }

  const where = filters.length > 0 ? and(...filters) : undefined;

  const order =
    query.sort === "pnl"
      ? desc(agents.pnl)
      : query.sort === "latency"
        ? agents.latencyMs
        : query.sort === "signals"
          ? desc(agents.signalsCount)
          : desc(agents.accuracy);

  const [items, countRows] = await Promise.all([
    db
      .select()
      .from(agents)
      .where(where)
      .orderBy(order)
      .limit(perPage)
      .offset((page - 1) * perPage),
    db.select({ count: sql<number>`count(*)::int` }).from(agents).where(where),
  ]);

  const total = countRows[0]?.count ?? 0;
  return {
    items: items.map(toAgentView),
    total,
    page,
    perPage,
    totalPages: Math.max(1, Math.ceil(total / perPage)),
  };
}

export async function getAgentDetail(id: number): Promise<{
  agent: AgentView;
  signals: SignalView[];
  events: { id: number; kind: string; message: string; createdAt: string }[];
} | null> {
  const [row] = await db.select().from(agents).where(eq(agents.id, id)).limit(1);
  if (!row) return null;

  const [signalRows, eventRows] = await Promise.all([
    db
      .select({ signal: signals, agent: agents })
      .from(signals)
      .innerJoin(agents, eq(signals.agentId, agents.id))
      .where(eq(signals.agentId, id))
      .orderBy(desc(signals.createdAt))
      .limit(6),
    db
      .select()
      .from(agentEvents)
      .where(eq(agentEvents.agentId, id))
      .orderBy(desc(agentEvents.createdAt))
      .limit(6),
  ]);

  return {
    agent: toAgentView(row),
    signals: signalRows.map(toSignalView),
    events: eventRows.map((event) => ({
      id: event.id,
      kind: event.kind,
      message: event.message,
      createdAt: event.createdAt.toISOString(),
    })),
  };
}

export async function runSwarmScan(count = 4): Promise<{ signals: SignalView[]; consensus: ConsensusView[] }> {
  await advanceMarket();
  const created = await generateSignals(Math.min(10, Math.max(1, count)));
  const recent = await getRecentSignals(220);
  return { signals: created, consensus: buildConsensus(recent) };
}
