/**
 * Agent template registry — faithful TypeScript port of the backend's
 * deterministic profile generator (backend/app/workers.py list_workers).
 *
 * These are 550 registered template profiles over one shared inference
 * core. They have NOT executed independently: accuracy/P&L/latency are
 * null (not measured), signalsCount is 0, and status is "template".
 * Nothing here claims independent agents or performance.
 */
import type { AgentStatus, AgentView } from "./types";
import type { MarketKey } from "./market";

const DEPARTMENTS = [
  "technical_analysis", "market_structure", "volume_liquidity", "volatility",
  "quantitative_research", "cross_asset", "equities_fundamentals", "macroeconomics",
  "foreign_exchange", "commodities", "fixed_income", "crypto_markets",
  "news_intelligence", "event_analysis", "portfolio_analytics", "data_quality",
  "risk_analytics", "pattern_recognition", "research_validation", "market_regimes",
];

const SPECIALTIES = [
  "trend", "momentum", "mean_reversion", "breakout", "pullback",
  "volume_profile", "order_book", "volatility", "correlation", "seasonality",
  "relative_strength", "macro_context", "fundamentals", "event_impact",
  "data_integrity", "statistical_validation", "market_breadth", "regime_detection",
  "support_resistance", "candlestick_patterns", "liquidity_conditions",
  "yield_curve", "cross_market_spillover", "risk_metrics", "anomaly_detection",
  "research_synthesis", "earnings_quality", "economic_surprise",
];

const SKILL_BY_DEPARTMENT: Record<string, string[]> = {
  technical_analysis: ["trader-scanner"],
  market_structure: ["trader-scanner"],
  volume_liquidity: ["trader-scanner"],
  volatility: ["trader-risk", "trader-timemachine"],
  quantitative_research: ["trader-timemachine"],
  cross_asset: ["trader-analyst", "trader-news"],
  equities_fundamentals: ["trader-analyst"],
  macroeconomics: ["trader-news", "trader-analyst"],
  foreign_exchange: ["trader-news"],
  commodities: ["trader-news"],
  fixed_income: ["trader-news", "trader-analyst"],
  crypto_markets: ["trader-news", "trader-scanner"],
  news_intelligence: ["trader-news"],
  event_analysis: ["trader-news", "trader-analyst"],
  portfolio_analytics: ["trader-risk", "trader-budget"],
  data_quality: ["trader-risk", "rea-ci-tests-audit"],
  risk_analytics: ["trader-risk", "trader-budget"],
  pattern_recognition: ["trader-scanner", "trader-timemachine"],
  research_validation: ["trader-timemachine", "trader-risk", "rea-ci-tests-audit", "rea-analysis-optimization", "reverse-engineer-anything", "rea-tool-design"],
  market_regimes: ["trader-timemachine", "trader-news"],
};

export type TemplateWorker = {
  id: string;
  name: string;
  department: string;
  specialty: string;
  model: string;
  status: "template";
  skill_refs: string[];
};

function titleCase(snake: string): string {
  return snake
    .replaceAll("_", " ")
    .split(" ")
    .map((word) => (word ? word[0]!.toUpperCase() + word.slice(1) : word))
    .join(" ");
}

/** Deterministic port of backend workers.py:list_workers (550 profiles). */
export function listTemplateWorkers(): TemplateWorker[] {
  const workers: TemplateWorker[] = [];
  for (let i = 0; i < 550; i += 1) {
    const department = DEPARTMENTS[i % DEPARTMENTS.length]!;
    const specialty = SPECIALTIES[Math.floor(i / DEPARTMENTS.length) % SPECIALTIES.length]!;
    const packSkillRefs = [
      `mm-skill-${String(((i * 2) % 300) + 1).padStart(3, "0")}`,
      `mm-skill-${String(((i * 2 + 1) % 300) + 1).padStart(3, "0")}`,
    ];
    workers.push({
      id: `worker_${String(i + 1).padStart(3, "0")}`,
      name: `${titleCase(specialty)} Analyst ${String(i + 1).padStart(3, "0")}`,
      department,
      specialty,
      model: "shared_central_intelligence",
      status: "template",
      skill_refs: [...(SKILL_BY_DEPARTMENT[department] ?? []), ...packSkillRefs],
    });
  }
  return workers;
}

const DEPARTMENT_FOCUS: Record<string, MarketKey | "macro"> = {
  crypto_markets: "crypto",
  foreign_exchange: "forex",
  commodities: "gold",
  equities_fundamentals: "us",
};

export function workerToAgentView(worker: {
  id: string;
  name: string;
  department: string;
  specialty: string;
  model?: string;
}): AgentView {
  const numericId = Number.parseInt(worker.id.replace(/^worker_/, ""), 10);
  const id = Number.isFinite(numericId) && numericId > 0 ? numericId : 0;
  return {
    id,
    codename: worker.name,
    callsign: worker.id,
    role: worker.department.replaceAll("_", " "),
    focus: DEPARTMENT_FOCUS[worker.department] ?? "macro",
    model: worker.model ?? "shared_central_intelligence",
    status: "template" as AgentStatus,
    accuracy: null,
    pnl: null,
    signalsCount: 0,
    latencyMs: null,
    hue: (id * 47) % 360,
    specialty: worker.specialty,
    generation: 1,
  };
}

export type AgentQueryParams = {
  q?: string | null;
  focus?: string | null;
  status?: string | null;
  sort?: string | null;
  page?: string | number | null;
  perPage?: string | number | null;
};

export type AgentListResult = {
  items: AgentView[];
  total: number;
  page: number;
  perPage: number;
  totalPages: number;
  dataOrigin: "backend-template-registry" | "template-registry" | "derived-verified-quotes";
  rosterKind: "template_identity_only";
  telemetryStatus: "UNAVAILABLE" | "DERIVED_FROM_VERIFIED_QUOTES";
};

export function assertUniqueStableAgentIds(views: AgentView[]): void {
  const seenIds = new Set<number>();
  const seenCallsigns = new Set<string>();
  for (const view of views) {
    if (seenIds.has(view.id)) {
      throw new Error(`Duplicate agent id detected: ${view.id}`);
    }
    if (seenCallsigns.has(view.callsign)) {
      throw new Error(`Duplicate agent callsign detected: ${view.callsign}`);
    }
    seenIds.add(view.id);
    seenCallsigns.add(view.callsign);
  }
}

export function queryAgents(
  views: AgentView[],
  params: AgentQueryParams,
  dataOrigin: AgentListResult["dataOrigin"],
): AgentListResult {
  assertUniqueStableAgentIds(views);
  const perPage = Math.max(1, Math.min(Number(params.perPage) || 12, 100));
  const page = Math.max(1, Number(params.page) || 1);
  const q = (params.q ?? "").trim().toLowerCase();
  const focus = params.focus && params.focus !== "all" ? params.focus : null;
  const status = params.status && params.status !== "all" ? params.status : null;
  const filtered = views.filter((agent) => {
    if (focus && agent.focus !== focus) return false;
    if (status && agent.status !== status) return false;
    if (q) {
      const haystack = `${agent.codename} ${agent.callsign} ${agent.role} ${agent.specialty}`.toLowerCase();
      if (!haystack.includes(q)) return false;
    }
    return true;
  });
  filtered.sort((a, b) => a.codename.localeCompare(b.codename));
  const total = filtered.length;
  const totalPages = Math.ceil(total / perPage);
  const start = (page - 1) * perPage;
  return {
    items: filtered.slice(start, start + perPage),
    total,
    page,
    perPage,
    totalPages,
    dataOrigin,
    rosterKind: "template_identity_only",
    telemetryStatus: dataOrigin === "derived-verified-quotes" ? "DERIVED_FROM_VERIFIED_QUOTES" : "UNAVAILABLE",
  };
}

/**
 * Load agent views: backend template registry when the configured
 * research backend answers, otherwise the faithful local port of the
 * same deterministic generator. Both sources describe the identical
 * 550 templates; neither carries execution/performance records.
 */
export async function loadAgentViews(
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
): Promise<{ views: AgentView[]; dataOrigin: AgentListResult["dataOrigin"] }> {
  const base = env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  if (base) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    try {
      const headers: Record<string, string> = { Accept: "application/json" };
      const token = env.MARKET_MIND_API_TOKEN?.trim();
      if (token) headers.Authorization = `Bearer ${token}`;
      const response = await fetchImpl(`${base}/api/workers?limit=550`, {
        headers,
        cache: "no-store",
        redirect: "error",
        signal: controller.signal,
      });
      if (response.ok) {
        const payload: any = await response.json().catch(() => null);
        const workers = Array.isArray(payload?.workers) ? payload.workers : null;
        if (workers && workers.length > 0) {
          return { views: workers.map((w: any) => workerToAgentView(w)), dataOrigin: "backend-template-registry" };
        }
      }
    } catch {
      // Fall through to the local deterministic registry.
    } finally {
      clearTimeout(timer);
    }
  }
  return { views: listTemplateWorkers().map(workerToAgentView), dataOrigin: "template-registry" };
}

export function findAgentView(views: AgentView[], idParam: string): AgentView | null {
  const trimmed = idParam.trim();
  const byCallsign = views.find((v) => v.callsign === trimmed);
  if (byCallsign) return byCallsign;
  const numeric = Number.parseInt(trimmed, 10);
  if (Number.isFinite(numeric)) return views.find((v) => v.id === numeric) ?? null;
  return null;
}
