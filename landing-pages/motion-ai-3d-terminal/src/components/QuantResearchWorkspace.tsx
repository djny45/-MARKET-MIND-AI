"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";

type TabKey = "statistical_arbitrage" | "options_analytics" | "stochastic_processes" | "market_microstructure" | "quant_concepts" | "monte_carlo_scenarios" | "statistical_validation" | "capacity_calibration" | "agent_runtime";

const TABS: Array<{ key: TabKey; label: string; objective: string; defaultParams: string }> = [
  {
    key: "statistical_arbitrage",
    label: "Statistical Arbitrage",
    objective: "PCA residual portfolio, OU mean reversion and S-score with turnover-penalized sizing",
    defaultParams: JSON.stringify({
      returns: [[0.01, 0.012], [0.008, 0.009], [-0.004, -0.005], [0.006, 0.007], [-0.009, -0.008], [0.011, 0.010], [0.002, 0.003], [-0.003, -0.002]],
      spread: [1.0, 0.5, -0.4, 0.2, 0.9, -0.8, 0.1, 0.3, -0.2, 0.6, 0.0, 0.4],
      s_scores: [2.0, 2.2, 0.2, -0.3, -2.0, -1.8, 0.0],
      window: 5,
    }, null, 2),
  },
  {
    key: "options_analytics",
    label: "Options Analytics",
    objective: "Black-Scholes Greeks, breakeven volatility and discrete delta-hedging research",
    defaultParams: JSON.stringify({
      spot: 100, strike: 100, maturity: 0.5, rate: 0.03,
      implied_vol: 0.20, realized_vol: 0.30, hedges_per_year: 12, paths: 60, seed: 202712,
    }, null, 2),
  },
  {
    key: "stochastic_processes",
    label: "Stochastic Processes",
    objective: "Stochastic simulation: geometric Brownian motion, Ornstein-Uhlenbeck and Heston",
    defaultParams: JSON.stringify({
      initial: 100, drift: 0.05, volatility: 0.2, horizon: 1, steps: 120, paths: 20, seed: 202712,
    }, null, 2),
  },
  {
    key: "market_microstructure",
    label: "Market Microstructure",
    objective: "Almgren-Chriss impact, Avellaneda-Stoikov quotes, square-root impact and Roll spread",
    defaultParams: JSON.stringify({
      shares: 10000, daily_volume: 100000, volatility: 0.02, eta: 0.0001, gamma: 0.000001,
      risk_aversion: 1000000, horizon_days: 1, slices: 10,
      mid_price: 100, inventory: 2, order_arrival: 10, time_horizon: 1,
      order_shares: 1000, average_daily_volume: 100000, daily_volatility: 0.02,
      prices: [100, 100.05, 99.95, 100.05, 99.95, 100.05, 99.95, 100.05],
    }, null, 2),
  },
  { key: "quant_concepts", label: "Quant Concepts", objective: "", defaultParams: "{}" },
  { key: "monte_carlo_scenarios", label: "Monte Carlo Scenarios", objective: "", defaultParams: "{}" },
  {
    key: "statistical_validation",
    label: "Statistical Validation",
    objective: "stationarity ADF KPSS residual diagnostics Ljung-Box ARCH heteroskedasticity bootstrap confidence walk-forward survivorship",
    defaultParams: JSON.stringify({
      returns: Array.from({ length: 80 }, (_, i) => 0.004 * Math.sin(i / 3) + 0.003 * Math.cos(i / 7)),
      n_boot: 200,
      lags: 8,
      seed: 202712,
    }, null, 2),
  },
  { key: "capacity_calibration", label: "Capacity & Impact", objective: "", defaultParams: "{}" },
  { key: "agent_runtime", label: "Agent Runtime", objective: "", defaultParams: "{}" },
];

const DEFAULT_SCENARIO_PARAMS = JSON.stringify({
  instrument: "BTCUSD", direction: "long", entry_price: 100, tp_pct: 2.0, sl_pct: 1.0,
  horizons: [10, 20], n_simulations: 1000, model: "gbm", seed: 202712, cost_bps: 5,
  volatility_multiplier: 1.0, sensitivity: true, audit: false,
  provenance: {
    source: "synthetic_educational_return_series", status: "SYNTHETIC",
    event_timestamp: "2026-12-01T00:00:00Z", retrieval_timestamp: "2026-12-01T00:00:00Z",
    currency: "USD", units: "simulated_returns",
  },
}, null, 2);

const DEFAULT_PROVENANCE = {
  source: "educational_research_workspace",
  status: "SYNTHETIC",
  event_timestamp: new Date().toISOString().slice(0, 19) + "Z",
  retrieval_timestamp: new Date().toISOString().slice(0, 19) + "Z",
  currency: "USD",
  units: "illustrative_numeric_series",
};

async function apiGet(path: string) {
  const response = await fetch(`/api/quant/${path}`, { cache: "no-store" });
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new Error(payload?.detail ?? `HTTP ${response.status}`);
  return payload;
}

async function apiPost(path: string, body: unknown) {
  const response = await fetch(`/api/quant/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    cache: "no-store",
    body: JSON.stringify(body),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new Error(payload?.detail ?? `HTTP ${response.status}`);
  return payload;
}

function findChartSeries(value: unknown, depth = 0): number[] | null {
  if (depth > 5 || value === null || typeof value !== "object") return null;
  if (Array.isArray(value)) {
    if (value.length >= 3 && value.length <= 400 && value.every((v) => typeof v === "number" && Number.isFinite(v))) {
      return value as number[];
    }
    return null;
  }
  for (const [key, child] of Object.entries(value as Record<string, unknown>)) {
    if (key === "inputs" || key === "limitations" || key === "model_assumptions") continue;
    const found = findChartSeries(child, depth + 1);
    if (found) return found;
  }
  return null;
}

function LineChart({ values, title }: { values: number[]; title: string }) {
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const W = 720, H = 180, pad = 12;
  const points = values.map((v, i) => {
    const x = pad + (i / Math.max(1, values.length - 1)) * (W - pad * 2);
    const y = H - pad - ((v - min) / span) * (H - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  return (
    <div className="panel rounded-sm p-3">
      <div className="label mb-2">{title}</div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={title}>
        <line x1={pad} y1={H - pad} x2={W - pad} y2={H - pad} stroke="#273244" />
        <polyline fill="none" stroke="#38bdf8" strokeWidth="2" points={points} />
      </svg>
      <div className="flex justify-between font-mono text-[9px] text-muted">
        <span>min {min.toFixed(4)}</span><span>{values.length} points</span><span>max {max.toFixed(4)}</span>
      </div>
    </div>
  );
}

export function QuantResearchWorkspace() {
  const [tab, setTab] = useState<TabKey>("statistical_arbitrage");
  const [paramsText, setParamsText] = useState(TABS[0].defaultParams);
  const [provenanceText, setProvenanceText] = useState(JSON.stringify(DEFAULT_PROVENANCE, null, 2));
  const [result, setResult] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [concepts, setConcepts] = useState<Array<{ slug: string; title: string; formula: string }>>([]);
  const [conceptSlug, setConceptSlug] = useState("no-arbitrage-pricing");
  const [concept, setConcept] = useState<unknown>(null);
  const [datasetCatalog, setDatasetCatalog] = useState<Record<string, Array<{ symbol: string; status: string; source: string | null; currency: string | null; intervals: string[] }>>>({});
  const [marketGroup, setMarketGroup] = useState("us");
  const [symbol, setSymbol] = useState("");
  const [interval, setInterval] = useState("1d");
  const [dataset, setDataset] = useState<Record<string, unknown> | null>(null);
  const [datasetError, setDatasetError] = useState<string | null>(null);
  const [useVerifiedHistory, setUseVerifiedHistory] = useState(false);
  const [allowProviderFetch, setAllowProviderFetch] = useState(false);
  const [scenarioParamsText, setScenarioParamsText] = useState(DEFAULT_SCENARIO_PARAMS);
  const [scenarioResult, setScenarioResult] = useState<Record<string, unknown> | null>(null);
  const [scenarioLoading, setScenarioLoading] = useState(false);
  const [universeResult, setUniverseResult] = useState<Record<string, unknown> | null>(null);
  const [universeLoading, setUniverseLoading] = useState(false);
  const [capacityResult, setCapacityResult] = useState<Record<string, unknown> | null>(null);
  const [capacityLoading, setCapacityLoading] = useState(false);
  const [agentTelemetry, setAgentTelemetry] = useState<Record<string, unknown> | null>(null);
  const [agentHealthTarget, setAgentHealthTarget] = useState("worker_001");
  const [agentHealthBusy, setAgentHealthBusy] = useState(false);
  const [cohortBusy, setCohortBusy] = useState(false);
  const [cohortSummary, setCohortSummary] = useState<Record<string, unknown> | null>(null);

  const active = TABS.find((item) => item.key === tab)!;

  useEffect(() => {
    apiGet("concepts").then((d) => setConcepts(d.concepts ?? [])).catch(() => undefined);
    apiGet("datasets").then((d) => setDatasetCatalog(d.market_groups ?? {})).catch(() => undefined);
  }, []);

  const groups = Object.keys(datasetCatalog).sort();
  const symbols = datasetCatalog[marketGroup] ?? [];
  const selectedSymbol = symbol && symbols.some((s) => s.symbol === symbol) ? symbol : (symbols[0]?.symbol ?? "");

  const loadHistory = useCallback(async () => {
    setDatasetError(null);
    setDataset(null);
    if (!selectedSymbol) { setDatasetError("No verified symbol available for this market."); return; }
    try {
      const query = new URLSearchParams({
        symbol: selectedSymbol, interval, marketGroup: marketGroup,
        limit: "500", min_observations: "20",
      });
      if (allowProviderFetch) query.set("allow_provider_fetch", "true");
      const loaded = await apiGet(`datasets/history?${query.toString()}`);
      setDataset(loaded);
      setUseVerifiedHistory(true);
      const parsed = JSON.parse(paramsText);
      parsed.prices = loaded.closes;
      parsed.returns = loaded.returns;
      parsed.spread = loaded.spread;
      parsed.s_scores = loaded.spread;
      setParamsText(JSON.stringify(parsed, null, 2));
      const p = loaded.provenance || {};
      setProvenanceText(JSON.stringify({
        source: p.provider_source || "verified_provider",
        status: p.status || "HISTORICAL",
        event_timestamp: loaded.observation_period?.end || "",
        retrieval_timestamp: loaded.retrieval_timestamp || "",
        currency: p.currency || "",
        units: p.units || "",
      }, null, 2));
    } catch (cause) {
      setDatasetError(cause instanceof Error ? cause.message : "Historical dataset unavailable");
    }
  }, [allowProviderFetch, interval, marketGroup, paramsText, selectedSymbol]);

  useEffect(() => {
    if (tab !== "quant_concepts") return;
    apiGet(`concepts/${conceptSlug}`).then(setConcept).catch((e) => setError(String(e)));
  }, [tab, conceptSlug]);

  const run = useCallback(async () => {
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const payload = JSON.parse(paramsText);
      const provenance = JSON.parse(provenanceText);
      const datasetRef = useVerifiedHistory && dataset && selectedSymbol
        ? { symbol: selectedSymbol, interval, market_group: marketGroup, limit: 500, min_observations: 20, allow_provider_fetch: allowProviderFetch }
        : undefined;
      const data = await apiPost("run", {
        objective: active.objective, payload, provenance,
        dataset: datasetRef, record: false,
      });
      setResult(data);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Research run failed");
    } finally {
      setLoading(false);
    }
  }, [active.objective, allowProviderFetch, dataset, interval, marketGroup, paramsText, provenanceText, selectedSymbol, useVerifiedHistory]);

  const download = async (format: "json" | "csv" | "pdf") => {
    if (!result) return;
    setError(null);
    try {
      const response = await fetch("/api/quant/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({ result, dataset: useVerifiedHistory ? dataset : null, format }),
      });
      if (!response.ok) {
        const payload = await response.json().catch(() => null);
        throw new Error(payload?.detail ?? `Export failed (HTTP ${response.status})`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `quant-research-${tab}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Export failed");
    }
  };

  const runScenario = useCallback(async () => {
    setScenarioLoading(true);
    setError(null);
    setScenarioResult(null);
    try {
      const payload = JSON.parse(scenarioParamsText);
      if (useVerifiedHistory && dataset && selectedSymbol) {
        payload.instrument = selectedSymbol;
        payload.dataset = {
          symbol: selectedSymbol, interval, market_group: marketGroup,
          limit: 500, min_observations: 20, allow_provider_fetch: allowProviderFetch,
        };
        delete payload.returns;
      }
      const response = await fetch("/api/research/scenarios/simulate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify(payload),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) throw new Error(data?.detail ?? `Simulation failed (HTTP ${response.status})`);
      setScenarioResult(data);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Simulation failed");
    } finally {
      setScenarioLoading(false);
    }
  }, [allowProviderFetch, dataset, interval, marketGroup, scenarioParamsText, selectedSymbol, useVerifiedHistory]);

  const exportScenario = async (format: "json" | "csv" | "pdf") => {
    if (!scenarioResult) return;
    setError(null);
    try {
      const response = await fetch("/api/quant/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({ result: scenarioResult, dataset: useVerifiedHistory ? dataset : null, format }),
      });
      if (!response.ok) {
        const payload = await response.json().catch(() => null);
        throw new Error(payload?.detail ?? `Export failed (HTTP ${response.status})`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `monte-carlo-scenario.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Export failed");
    }
  };

  const runUniverseValidation = useCallback(async () => {
    setUniverseLoading(true);
    setError(null);
    setUniverseResult(null);
    try {
      const response = await fetch("/api/research/scenarios/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({
          market_groups: [marketGroup],
          max_symbols: 5,
          horizon: 10,
          n_simulations: 1000,
          windows: 2,
          seed: 202712,
          allow_provider_fetch: allowProviderFetch,
        }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) throw new Error(data?.detail ?? `Validation failed (HTTP ${response.status})`);
      setUniverseResult(data);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Validation failed");
    } finally {
      setUniverseLoading(false);
    }
  }, [allowProviderFetch, marketGroup]);

  const exportUniverse = async (format: "json" | "csv" | "pdf") => {
    if (!universeResult) return;
    setError(null);
    try {
      const response = await fetch("/api/quant/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({ result: universeResult, format }),
      });
      if (!response.ok) {
        const payload = await response.json().catch(() => null);
        throw new Error(payload?.detail ?? `Export failed (HTTP ${response.status})`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `walk-forward-validation.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Export failed");
    }
  };

  const runCapacityCalibration = useCallback(async () => {
    setCapacityLoading(true);
    setError(null);
    setCapacityResult(null);
    try {
      const response = await fetch("/api/research/capacity/calibrate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({
          market_groups: [marketGroup],
          max_symbols: 25,
          limit: 300,
          n_boot: 200,
          seed: 202712,
          allow_provider_fetch: allowProviderFetch,
          include_trade_level_kyle: true,
          trade_flow_limit: 1000,
          trade_bucket_seconds: 60,
          trade_window_pages: 10,
        }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) throw new Error(data?.detail ?? `Calibration failed (HTTP ${response.status})`);
      setCapacityResult(data);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Calibration failed");
    } finally {
      setCapacityLoading(false);
    }
  }, [allowProviderFetch, marketGroup]);

  const exportCapacity = async (format: "json" | "csv" | "pdf") => {
    if (!capacityResult) return;
    setError(null);
    try {
      const response = await fetch("/api/quant/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({ result: capacityResult, format }),
      });
      if (!response.ok) {
        const payload = await response.json().catch(() => null);
        throw new Error(payload?.detail ?? `Export failed (HTTP ${response.status})`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `capacity-calibration.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Export failed");
    }
  };

  const loadAgentTelemetry = useCallback(async () => {
    try {
      const response = await fetch("/api/agent-live/telemetry?limit=50", { cache: "no-store" });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(payload?.detail ?? `Telemetry failed (HTTP ${response.status})`);
      setAgentTelemetry(payload);
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Agent telemetry unavailable");
    }
  }, []);

  const runAgentHealthCheck = async () => {
    setAgentHealthBusy(true);
    setError(null);
    try {
      const response = await fetch(`/api/agent-live/workers/${encodeURIComponent(agentHealthTarget)}/health`, {
        method: "POST", headers: { "Content-Type": "application/json" }, cache: "no-store", body: "{}",
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(payload?.detail ?? `Health check failed (HTTP ${response.status})`);
      await loadAgentTelemetry();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Health check failed");
    } finally {
      setAgentHealthBusy(false);
    }
  };

  const activateCohort = async () => {
    setCohortBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/agent-live/activate/cohort", {
        method: "POST", headers: { "Content-Type": "application/json" },
        cache: "no-store", body: JSON.stringify({ limit: 20, max_concurrency: 2 }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(payload?.detail ?? `Activation failed (HTTP ${response.status})`);
      setCohortSummary(payload);
      await loadAgentTelemetry();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Cohort activation failed");
    } finally {
      setCohortBusy(false);
    }
  };

  const chartSeries = result ? findChartSeries(result) : null;
  const conceptChart = concept ? findChartSeries(concept) : null;

  return (
    <main className="mx-auto max-w-[1600px] space-y-3 px-3 py-4">
      <header className="panel flex flex-wrap items-center justify-between gap-3 rounded-sm p-4">
        <div>
          <div className="label text-iris">MARKET MIND AI · QUANT RESEARCH</div>
          <h1 className="mt-1 font-mono text-base font-bold text-ink">Educational Quantitative Analytics</h1>
          <p className="mt-1 text-xs text-muted">
            Validated numerical methods on explicit inputs or labelled simulations. Research only — no broker, wallet, order routing or live trading claims.
          </p>
        </div>
        <Link href="/" className="rounded-sm border border-line-bright px-3 py-1.5 font-mono text-[10px] text-aqua uppercase hover:border-aqua">← Return to terminal</Link>
      </header>

      <nav className="flex flex-wrap gap-1" aria-label="Research workspaces">
        {TABS.map((item) => (
          <button
            key={item.key}
            type="button"
            onClick={() => {
              setTab(item.key); setParamsText(item.defaultParams); setResult(null); setError(null);
              if (item.key === "agent_runtime") void loadAgentTelemetry();
            }}
            className={`rounded-sm border px-3 py-1.5 font-mono text-[10px] uppercase ${
              tab === item.key ? "border-iris bg-iris/15 font-bold text-iris-bright" : "border-line bg-panel/70 text-muted hover:text-ink"
            }`}
          >
            {item.label}
          </button>
        ))}
      </nav>

      <section className="panel rounded-sm p-3" aria-label="Verified historical dataset selector">
        <div className="flex flex-wrap items-end gap-2">
          <div>
            <div className="label mb-1">Market</div>
            <select value={marketGroup} onChange={(e) => { setMarketGroup(e.target.value); setSymbol(""); setDataset(null); }} className="rounded-sm border border-line bg-void px-2 py-1 font-mono text-[10px] text-ink">
              {(groups.length ? groups : ["us", "india", "forex", "crypto", "commodities"]).map((g) => <option key={g} value={g}>{g.toUpperCase()}</option>)}
            </select>
          </div>
          <div>
            <div className="label mb-1">Verified symbol</div>
            <select value={selectedSymbol} onChange={(e) => { setSymbol(e.target.value); setDataset(null); }} className="rounded-sm border border-line bg-void px-2 py-1 font-mono text-[10px] text-ink">
              {symbols.length ? symbols.map((s) => <option key={s.symbol} value={s.symbol}>{s.symbol} · {s.status}</option>) : <option value="">UNAVAILABLE</option>}
            </select>
          </div>
          <div>
            <div className="label mb-1">Interval</div>
            <select value={interval} onChange={(e) => { setInterval(e.target.value); setDataset(null); }} className="rounded-sm border border-line bg-void px-2 py-1 font-mono text-[10px] text-ink">
              {["15m", "1h", "4h", "1d"].map((i) => <option key={i} value={i}>{i}</option>)}
            </select>
          </div>
          <button type="button" onClick={() => void loadHistory()} className="rounded-sm border border-aqua/50 bg-aqua/10 px-3 py-1.5 font-mono text-[10px] text-aqua uppercase hover:border-aqua">{allowProviderFetch ? "Fetch provider (read-only)" : "Load verified history"}</button>
          <label className="flex items-center gap-1.5 font-mono text-[9px] uppercase text-muted">
            <input type="checkbox" checked={allowProviderFetch} onChange={(e) => { setAllowProviderFetch(e.target.checked); setDataset(null); }} />
            Allow provider fetch
          </label>
          <label className="ml-auto flex items-center gap-1.5 font-mono text-[9px] uppercase text-muted">
            <input type="checkbox" checked={useVerifiedHistory} onChange={(e) => setUseVerifiedHistory(e.target.checked)} disabled={!dataset} />
            Attach verified dataset to run
          </label>
        </div>
        {datasetError ? <p className="mt-2 font-mono text-[10px] text-amber" role="status">{datasetError}</p> : null}
        {dataset ? (
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[9px] text-muted">
            <span className="text-mint">HISTORICAL VERIFIED · {String((dataset.provenance as Record<string, unknown>)?.provider_source ?? "")}</span>
            <span>period {String((dataset.observation_period as Record<string, unknown>)?.start ?? "")} → {String((dataset.observation_period as Record<string, unknown>)?.end ?? "")}</span>
            <span>{String(dataset.count ?? 0)} bars</span>
            <span>retrieved {String(dataset.retrieval_timestamp ?? "—")}</span>
            <span>currency {String((dataset.provenance as Record<string, unknown>)?.currency ?? "—")} · {String((dataset.provenance as Record<string, unknown>)?.units ?? "—")}</span>
            <span>missing candles {String((dataset.diagnostics as Record<string, unknown>)?.missing_candles ?? 0)}</span>
          </div>
        ) : null}
      </section>

      {tab === "agent_runtime" ? (
        <section className="panel rounded-sm p-3 space-y-3" data-testid="agent-runtime-telemetry">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="label">Activated research-agent runtime · real backend telemetry</div>
              <p className="m-0 mt-1 font-mono text-[9px] text-muted">
                550 registered templates share one intelligence core. READY requires a real health check and a completed research task with provenance; no independent models or trading execution.
              </p>
            </div>
            <div className="flex items-center gap-1">
              <input
                aria-label="Agent ID for health check"
                value={agentHealthTarget}
                onChange={(e) => setAgentHealthTarget(e.target.value)}
                className="w-28 rounded-sm border border-line bg-void px-2 py-1 font-mono text-[10px] text-ink"
              />
              <button type="button" onClick={() => void runAgentHealthCheck()} disabled={agentHealthBusy} className="rounded-sm border border-aqua/50 bg-aqua/10 px-2 py-1 font-mono text-[10px] text-aqua uppercase disabled:opacity-50">
                {agentHealthBusy ? "Checking…" : "Run health check"}
              </button>
              <button type="button" onClick={() => void activateCohort()} disabled={cohortBusy} className="rounded-sm border border-iris/50 bg-iris/10 px-2 py-1 font-mono text-[9px] text-iris-bright uppercase disabled:opacity-50">
                {cohortBusy ? "Activating…" : "Activate 20 leads"}
              </button>
              <button type="button" onClick={() => void loadAgentTelemetry()} className="rounded-sm border border-line-bright px-2 py-1 font-mono text-[9px] text-muted uppercase">Refresh</button>
            </div>
          </div>
          {agentTelemetry ? (
            <>
              <div className="font-mono text-[9px] text-muted">
                registered {String(agentTelemetry.registered_agent_profiles)} · {Object.entries((agentTelemetry.status_counts as Record<string, number>) ?? {}).map(([k, v]) => `${k.toLowerCase()} ${v}`).join(" · ")} · heartbeats {String(agentTelemetry.workers_with_heartbeat)} · offline {String(agentTelemetry.offline_workers)} · core {String((agentTelemetry.shared_intelligence_core as Record<string, unknown>)?.status ?? "unknown")} · skills actually executed {((agentTelemetry.skill_executions as unknown[]) ?? []).filter((s) => (s as Record<string, unknown>).status === "EXECUTED").length}
              </div>
              <div className="overflow-x-auto">
                <table className="w-full font-mono text-[9px]">
                  <thead><tr className="text-left text-muted uppercase"><th className="py-1">Agent</th><th>Department</th><th>Lifecycle</th><th>Health</th><th>Heartbeat</th><th>Permitted tools</th></tr></thead>
                  <tbody>
                    {((agentTelemetry.agents as Array<Record<string, unknown>>) ?? []).filter((a) => a.status !== "REGISTERED").slice(0, 50).map((a) => {
                      const hb = a.heartbeat as Record<string, unknown> | undefined;
                      const h = a.health as Record<string, unknown> | undefined;
                      return (
                        <tr key={String(a.worker_id)} className="border-t border-line/60">
                          <td className="py-1 text-ink">{String(a.worker_id)}</td>
                          <td className="text-muted">{String(a.department)}</td>
                          <td className={a.status === "READY" ? "text-mint" : "text-amber"}>{String(a.status)}</td>
                          <td>{h ? `${String(h.status)} · ${String(h.duration_ms)}ms${h.error ? ` · ${String(h.error).slice(0, 80)}` : ""}` : "—"}</td>
                          <td>{hb?.online ? `online ${String(hb.state)} (${String(hb.process_id)})` : "offline / none"}</td>
                          <td className="text-muted">{((a.permitted_tools as string[]) ?? []).join(", ")}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                {((agentTelemetry.agents as Array<Record<string, unknown>>) ?? []).every((a) => a.status === "REGISTERED") ? (
                  <p className="font-mono text-[9px] text-muted">No agents have passed a runtime health check yet. Run a health check above to activate one from the existing registry.</p>
                ) : null}
              </div>
              <div className="space-y-1 font-mono text-[9px] text-muted">
                {((agentTelemetry.recent_tasks as Array<Record<string, unknown>>) ?? []).map((t) => (
                  <div key={String(t.task_id)}>TASK {String(t.worker_id)} · {String(t.status)} · {String(t.task_id)} · {String(t.updated_at)}</div>
                ))}
                {((agentTelemetry.skill_executions as Array<Record<string, unknown>>) ?? []).map((s) => (
                  <div key={String(s.execution_id)}>SKILL {String(s.worker_id)} · {String(s.skill_id)} · {String(s.status)} · {String(s.duration_ms)}ms · {String(s.output_sha256 ?? s.error ?? "")}</div>
                ))}
                {cohortSummary ? (
                  <div className="text-ink">
                    COHORT {String(cohortSummary.cohort_size)} · ready {String(cohortSummary.ready_count)} · failed {String(cohortSummary.failed_count)} · {String(cohortSummary.duration_seconds)}s · {((cohortSummary.ready_agent_ids as string[]) ?? []).join(", ")}
                  </div>
                ) : null}
                {((cohortSummary?.failed_agents as Array<Record<string, unknown>>) ?? []).map((f) => (
                  <div key={String(f.worker_id)} className="text-amber">COHORT FAILED {String(f.worker_id)} · {String(f.error ?? "unavailable")}</div>
                ))}
                {((agentTelemetry.dead_letters as Array<Record<string, unknown>>) ?? []).map((d) => (
                  <div key={String(d.task_id)} className="text-amber">DEAD-LETTER {String(d.task_id)} · {String(d.reason)}</div>
                ))}
              </div>
            </>
          ) : <p className="font-mono text-[9px] text-muted">Loading runtime telemetry…</p>}
        </section>
      ) : tab === "capacity_calibration" ? (
        <section className="panel rounded-sm p-3 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="label">Provider-backed capacity &amp; impact research · {marketGroup.toUpperCase()}</div>
              <p className="m-0 mt-1 font-mono text-[9px] text-muted">
                Verified historical volume, turnover and realized volatility; square-root and Almgren-Chriss estimates with documented uncalibrated coefficients. Not executable trading limits.
              </p>
            </div>
            <div className="flex gap-1">
              <button type="button" onClick={() => void runCapacityCalibration()} disabled={capacityLoading} className="rounded-sm border border-aqua/50 bg-aqua/10 px-3 py-1.5 font-mono text-[10px] text-aqua uppercase disabled:opacity-50">
                {capacityLoading ? "Calibrating…" : "Calibrate verified instruments"}
              </button>
              {(["json", "csv", "pdf"] as const).map((fmt) => (
                <button key={fmt} type="button" onClick={() => void exportCapacity(fmt)} disabled={!capacityResult} className="rounded-sm border border-line-bright px-2 py-1.5 font-mono text-[9px] text-muted uppercase disabled:opacity-40">
                  {fmt}
                </button>
              ))}
            </div>
          </div>
          {capacityResult ? (
            <>
              <div className="font-mono text-[9px] text-muted">
                {(() => {
                  const cov = capacityResult.coverage as Record<string, unknown> | undefined;
                  const fdr = capacityResult.multiple_testing_control as Record<string, unknown> | undefined;
                  return `discovered ${String(cov?.total_instruments_discovered ?? capacityResult.instruments_requested)} · verified obs ${String(cov?.instruments_with_verified_observations ?? "—")} · eligible ${String(capacityResult.instruments_calibrated)} · excluded ${String(cov?.instruments_excluded ?? capacityResult.instruments_unavailable)} · insufficient ${String(cov?.instruments_insufficient_samples ?? "—")} · no volume ${String(cov?.instruments_missing_volume ?? "—")} · no spread/depth ${String(cov?.instruments_missing_spread ?? "—")}/${String(cov?.instruments_missing_depth ?? "—")} · OOS ${String(cov?.instruments_successful_oos ?? "—")} · FDR ${String(fdr?.discoveries ?? 0)} (${String(fdr?.tests_entered ?? 0)} in / ${String(fdr?.tests_excluded ?? 0)} excluded) · ${String(capacityResult.calibration_version)} · ${String(capacityResult.capacity_disclaimer)}`;
                })()}
              </div>
              <div className="overflow-x-auto">
                <table className="w-full font-mono text-[9px]">
                  <thead><tr className="text-left text-muted uppercase"><th className="py-1">Instrument</th><th>Provider / Symbol</th><th>Obs / Period</th><th>ADV + 95% CI</th><th>Vol CV</th><th>Turnover</th><th>Ann Vol</th><th>Sqrt k</th><th>Impact 0.1% / 5% bps</th><th>AC cost / status</th><th>Walk-forward</th><th>Validation</th></tr></thead>
                  <tbody>
                    {((capacityResult.instruments as Array<Record<string, unknown>>) ?? []).map((row) => {
                      const obs = row.observed as Record<string, unknown> | undefined;
                      const vol = obs?.volume as Record<string, number | Record<string, number>> | undefined;
                      const ci = vol?.bootstrap_ci_95 as Record<string, number> | undefined;
                      const turn = obs?.turnover as Record<string, number> | undefined;
                      const impact = ((row.derived_estimates as Record<string, unknown> | undefined)?.impact) as Record<string, unknown> | undefined;
                      const coeff = impact?.square_root_coefficient_calibration as Record<string, unknown> | undefined;
                      const sqrtRows = impact?.square_root_impact as Array<Record<string, number>> | undefined;
                      const p01 = sqrtRows?.find((item) => Math.abs(item.participation_rate - 0.001) < 1e-9);
                      const p05 = sqrtRows?.find((item) => Math.abs(item.participation_rate - 0.05) < 1e-9);
                      const ac = impact?.almgren_chriss as Record<string, unknown> | undefined;
                      const period = row.historical_period as Record<string, unknown> | undefined;
                      const wf = row.walk_forward_volatility_validation as Record<string, unknown> | undefined;
                      return (
                        <tr key={String(row.instrument)} className="border-t border-line/60">
                          <td className="py-1 text-ink">{String(row.instrument)}</td>
                          <td className="text-muted">{String(row.provider ?? row.reason ?? "—")}{row.provider_symbol ? ` / ${String(row.provider_symbol)}` : ""}</td>
                          <td className="text-muted">{String(row.observation_count ?? "—")} · {String(period?.start ?? "—")?.slice(0, 10)} → {String(period?.end ?? "—")?.slice(0, 10)}</td>
                          <td>{vol ? `${Number(vol.average_daily_volume).toLocaleString(undefined, { maximumFractionDigits: 0 })} [${ci ? Number(ci.lower).toLocaleString(undefined, { maximumFractionDigits: 0 }) : "—"}, ${ci ? Number(ci.upper).toLocaleString(undefined, { maximumFractionDigits: 0 }) : "—"}]${ci?.method ? ` · ${String(ci.method)}` : ""}` : "UNAVAILABLE"}</td>
                          <td>{vol?.volume_coefficient_of_variation ? Number(vol.volume_coefficient_of_variation).toFixed(3) : "UNAVAILABLE"}</td>
                          <td>{turn ? turn.average_daily_turnover.toLocaleString(undefined, { maximumFractionDigits: 0 }) : "UNAVAILABLE"}</td>
                          <td>{obs ? (Number(obs.annualized_realized_volatility) * 100).toFixed(2) + "%" : "—"}</td>
                          <td>{coeff ? `${Number(coeff.coefficient).toFixed(3)} (${String(coeff.status)})${coeff.estimator_comparison ? ` · LSQ ratio ${Number((coeff.estimator_comparison as Record<string, unknown>).ratio_least_squares_to_median ?? NaN).toFixed(2)}` : ""}` : "UNAVAILABLE"}</td>
                          <td>{p01 && p05 ? `${p01.relative_impact_bps.toFixed(2)} / ${p05.relative_impact_bps.toFixed(2)}` : "UNAVAILABLE"}</td>
                          <td>{ac ? `${Number(ac.total_estimated_cost).toExponential(2)} (${String(ac.calibration_status)})` : "UNAVAILABLE"}</td>
                          <td>{wf?.status ? `${String(wf.status)} · ${String(wf.windows)} windows · RMSE ${Number(wf.rmse_daily_volatility ?? 0).toFixed(4)}` : "UNAVAILABLE"}</td>
                          <td className="text-amber">{String(row.validation_status ?? row.status ?? "—")}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <div className="space-y-1 font-mono text-[9px] text-muted">
                {((capacityResult.instruments as Array<Record<string, unknown>>) ?? []).map((row) => {
                  const missing = (row.unavailable_measurements as Array<Record<string, string>> | undefined) ?? [];
                  const warnings = (row.data_quality_warnings as string[] | undefined) ?? [];
                  const fdrTests = (row.fdr_tests as Array<Record<string, unknown>> | undefined) ?? [];
                  if (!missing.length && !warnings.length && !fdrTests.length) return null;
                  return (
                    <div key={`${String(row.instrument)}-diag`}>
                      <span className="text-ink">{String(row.instrument)}</span>
                      {missing.map((m) => ` · UNAVAILABLE ${m.measurement}: ${m.reason}`).join("")}
                      {warnings.length ? ` · WARN ${warnings.join("; ")}` : ""}
                      {fdrTests.length ? ` · FDR ${fdrTests.map((t) => `${String(t.test)} raw_p=${t.p_value === null ? "UNAVAILABLE" : Number(t.p_value).toFixed(4)} q=${t.q_value === null ? "excluded" : Number(t.q_value).toFixed(4)} [${String(t.method ?? "unspecified")}]`).join(", ")}` : ""}
                      {row.reason ? ` · EXCLUDED ${String(row.reason)}` : ""}
                      {(() => {
                        const models = (row.model_comparison as Record<string, unknown> | undefined)?.models as Array<Record<string, unknown>> | undefined;
                        return models?.length ? ` · MODELS ${models.map((m) => `${String(m.model)}=${String(m.validation_status)}`).join(", ")}` : "";
                      })()}
                      {(() => {
                        const tk = row.trade_level_kyle_lambda as Record<string, unknown> | undefined;
                        if (!tk) return "";
                        return tk.status === "CALCULATED"
                          ? ` · TRADE-KYLE λ=${Number(tk.lambda ?? 0).toExponential(2)} R²=${Number(tk.r_squared ?? 0).toFixed(3)} n=${String(tk.observations)} (${String(tk.validation_status)})`
                          : ` · TRADE-KYLE UNAVAILABLE: ${String(tk.reason ?? "unavailable")}`;
                      })()}
                    </div>
                  );
                })}
              </div>
            </>
          ) : null}
        </section>
      ) : tab === "statistical_validation" ? (
        <section className="grid grid-cols-1 gap-3 lg:grid-cols-[380px_minmax(0,1fr)]">
          <div className="panel rounded-sm p-3 space-y-2">
            <div className="label">Validation inputs (JSON)</div>
            <textarea
              value={paramsText}
              onChange={(e) => setParamsText(e.target.value)}
              rows={14}
              aria-label="Statistical validation inputs JSON"
              className="w-full rounded-sm border border-line bg-void p-2 font-mono text-[10px] text-ink outline-none focus:border-aqua"
            />
            <button type="button" onClick={() => void run()} disabled={loading} className="w-full rounded-sm border border-iris bg-iris/15 py-1.5 font-mono text-[10px] font-bold text-iris-bright uppercase disabled:opacity-50">
              {loading ? "Validating…" : "Run statistical validation"}
            </button>
            <div className="flex gap-1">
              {(["json", "csv", "pdf"] as const).map((fmt) => (
                <button key={fmt} type="button" onClick={() => void download(fmt)} disabled={!result} className="flex-1 rounded-sm border border-line-bright py-1 font-mono text-[9px] text-muted uppercase disabled:opacity-40">
                  {fmt}
                </button>
              ))}
            </div>
            <p className="m-0 font-mono text-[9px] leading-relaxed text-muted">
              ADF/KPSS/Ljung-Box/ARCH-LM, bootstrap CI and Benjamini-Hochberg FDR on caller-supplied or verified historical returns. Walk-forward reuse: historical_forecasting. No live trading claim.
            </p>
          </div>
          <div className="space-y-3">
            {(() => {
              const validation = ((result as Record<string, unknown>)?.results as Record<string, Record<string, unknown>> | undefined)?.statistical_validation;
              if (!validation) return null;
              const methods = (validation as Record<string, Record<string, unknown>>).residual_diagnostics;
              const diag = methods?.tests as Record<string, Record<string, unknown>> | undefined;
              const ci = methods?.bootstrap_mean_ci as Record<string, number> | undefined;
              return (
                <div className="panel rounded-sm p-3 space-y-2">
                  <div className="label">Residual diagnostics</div>
                  <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                    {[
                      ["ADF stationary", diag?.adf?.stationary_at_5],
                      ["KPSS stationary", diag?.kpss?.stationary_at_5],
                      ["Ljung-Box p", diag?.ljung_box?.p_value],
                      ["ARCH-LM p", diag?.arch_lm?.p_value],
                    ].map(([label, value]) => (
                      <div key={String(label)} className="rounded-sm border border-line/70 bg-panel/50 p-2">
                        <div className="font-mono text-[8.5px] uppercase text-muted">{String(label)}</div>
                        <div className="font-mono text-sm font-bold text-ink">
                          {typeof value === "boolean" ? (value ? "YES" : "NO") : typeof value === "number" ? value.toFixed(4) : "—"}
                        </div>
                      </div>
                    ))}
                  </div>
                  {ci ? (
                    <div className="font-mono text-[9px] text-muted">
                      Bootstrap mean 95% CI: [{ci.lower?.toFixed(5)} , {ci.upper?.toFixed(5)}] · FDR q-values: {String((methods?.multiple_testing_control as Record<string, number[]>)?.q_values?.length ?? 0)} tests
                    </div>
                  ) : null}
                </div>
              );
            })()}
            {chartSeries ? <LineChart values={chartSeries} title="Validation · computed series" /> : null}
            <div className="panel rounded-sm p-3">
              <div className="label mb-2">Computed validation output</div>
              <pre className="max-h-[520px] overflow-auto font-mono text-[10px] text-ink">{JSON.stringify(result, null, 2)}</pre>
            </div>
          </div>
        </section>
      ) : tab === "monte_carlo_scenarios" ? (
        <section className="grid grid-cols-1 gap-3 lg:grid-cols-[380px_minmax(0,1fr)]">
          <div className="panel rounded-sm p-3 space-y-2">
            <div className="label">Scenario parameters (JSON)</div>
            <textarea
              value={scenarioParamsText}
              onChange={(e) => setScenarioParamsText(e.target.value)}
              rows={16}
              aria-label="Monte Carlo scenario parameters JSON"
              className="w-full rounded-sm border border-line bg-void p-2 font-mono text-[10px] text-ink outline-none focus:border-aqua"
            />
            <button type="button" onClick={() => void runScenario()} disabled={scenarioLoading} className="w-full rounded-sm border border-iris bg-iris/15 py-1.5 font-mono text-[10px] font-bold text-iris-bright uppercase disabled:opacity-50">
              {scenarioLoading ? "Simulating paths…" : "Run scenario intelligence"}
            </button>
            <div className="flex gap-1">
              {(["json", "csv", "pdf"] as const).map((fmt) => (
                <button key={fmt} type="button" onClick={() => void exportScenario(fmt)} disabled={!scenarioResult} className="flex-1 rounded-sm border border-line-bright py-1 font-mono text-[9px] text-muted uppercase disabled:opacity-40">
                  {fmt}
                </button>
              ))}
            </div>
            <p className="m-0 font-mono text-[9px] leading-relaxed text-amber">
              SIMULATED RESULTS — not historical observations, not a forecast, no guaranteed returns and no order execution.
              Attach a verified dataset above to replace the labelled synthetic educational return series.
            </p>
          </div>
          <div className="space-y-3">
            {scenarioResult ? (
              <>
                <div className="panel rounded-sm p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="label text-iris">{String(scenarioResult.simulation_id ?? "")} · {String(scenarioResult.model_version ?? "")}</span>
                    <span className="font-mono text-[9px] uppercase text-amber">{String(scenarioResult.data_classification ?? "")}</span>
                  </div>
                  <div className="mt-1 font-mono text-[10px] text-muted">
                    {String(scenarioResult.instrument)} · {String(scenarioResult.direction)} · {String((scenarioResult.simulation as Record<string, unknown>)?.scenario_count ?? "")} paths · model {String((scenarioResult.simulation as Record<string, unknown>)?.model ?? "")}
                  </div>
                  <div className="mt-1 font-mono text-[9px] text-muted">
                    Provenance: {String((scenarioResult.provenance as Record<string, unknown>)?.status ?? "UNKNOWN")} · {String((scenarioResult.provenance as Record<string, unknown>)?.source ?? "unattributed")} · order-flow {String((scenarioResult.order_flow_integration as Record<string, unknown>)?.status ?? "UNAVAILABLE")}
                  </div>
                  {(() => {
                    const d = (scenarioResult.simulation as Record<string, unknown>)?.distribution_diagnostics as Record<string, number | null> | undefined;
                    return d ? (
                      <div className="mt-1 font-mono text-[9px] text-muted">
                        Diagnostics: excess kurtosis {d.excess_kurtosis?.toFixed(2) ?? "—"} · lag-1 return autocorr {d.lag1_return_autocorrelation?.toFixed(3) ?? "—"} · squared-return autocorr {d.lag1_squared_return_autocorrelation?.toFixed(3) ?? "—"}
                      </div>
                    ) : null;
                  })()}
                </div>
                {((scenarioResult.horizon_results as Array<Record<string, unknown>>) ?? []).map((h) => (
                  <div key={String(h.horizon_steps)} className="panel rounded-sm p-3 space-y-2">
                    <div className="label">Horizon {String(h.horizon_steps)} steps</div>
                    <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                      {[
                        ["TP probability", Number(h.tp_probability), "#10b981"],
                        ["SL probability", Number(h.sl_probability), "#ef4444"],
                        ["Neither", Number(h.neither_probability), "#94a3b8"],
                        ["Ambiguous gap", Number(h.ambiguous_gap_probability), "#f59e0b"],
                      ].map(([label, value, color]) => (
                        <div key={String(label)} className="rounded-sm border border-line/70 bg-panel/50 p-2">
                          <div className="font-mono text-[8.5px] uppercase text-muted">{String(label)}</div>
                          <div className="font-mono text-sm font-bold tabular-nums" style={{ color: String(color) }}>{(Number(value) * 100).toFixed(1)}%</div>
                          <div className="mt-1 h-1 rounded bg-void"><div className="h-1 rounded" style={{ width: `${Math.min(100, Number(value) * 100)}%`, background: String(color) }} /></div>
                        </div>
                      ))}
                    </div>
                    <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-[9px] text-muted">
                      <span>Expected return <strong className="text-ink">{(Number(h.expected_return) * 100).toFixed(3)}%</strong></span>
                      <span>Median <strong className="text-ink">{(Number(h.median_return) * 100).toFixed(3)}%</strong></span>
                      <span>Expected shortfall 95% <strong className="text-rose">{Number(h.expected_shortfall_95) !== null ? (Number(h.expected_shortfall_95) * 100).toFixed(3) + "%" : "—"}</strong></span>
                      <span>P95 max drawdown <strong className="text-amber">{(((h.max_drawdown_percentiles as Record<string, number>)?.["95"] ?? 0) * 100).toFixed(2)}%</strong></span>
                    </div>
                    {(() => {
                      const pct = h.return_percentiles as Record<string, number> | undefined;
                      return pct ? <LineChart values={Object.values(pct)} title={`Horizon ${String(h.horizon_steps)} · return percentiles (1,5,25,50,75,95,99)`} /> : null;
                    })()}
                  </div>
                ))}
                {scenarioResult.bayesian_intelligence ? (
                  <div className="panel rounded-sm p-3">
                    <div className="label mb-1">Bayesian intelligence · correlation guarded</div>
                    <div className="font-mono text-[10px] text-muted">
                      Prior {((scenarioResult.bayesian_intelligence as Record<string, number>).prior_probability * 100).toFixed(1)}% → Posterior {((scenarioResult.bayesian_intelligence as Record<string, number>).posterior_probability * 100).toFixed(1)}%
                    </div>
                    <p className="m-0 mt-1 font-mono text-[9px] text-muted">{String((scenarioResult.bayesian_intelligence as Record<string, unknown>).double_counting_guard ?? "")}</p>
                  </div>
                ) : null}
                {scenarioResult.out_of_sample_validation ? (
                  <div className="panel rounded-sm p-3">
                    <div className="label mb-1">Historical out-of-sample comparison</div>
                    <pre className="max-h-40 overflow-auto font-mono text-[9px] text-muted">{JSON.stringify(scenarioResult.out_of_sample_validation, null, 2)}</pre>
                  </div>
                ) : null}
                <div className="panel rounded-sm p-3">
                  <div className="label mb-1">Assumptions &amp; limitations</div>
                  <ul className="list-disc pl-4 text-[10px] text-muted">
                    {((scenarioResult.assumptions as string[]) ?? []).map((item, index) => <li key={index}>{item}</li>)}
                  </ul>
                </div>
              </>
            ) : (
              <p className="font-mono text-[10px] text-muted">Configure a trade setup and run the Monte Carlo scenario engine. No fabricated probabilities are shown before simulation.</p>
            )}
          </div>

          <div className="panel rounded-sm p-3 space-y-2 lg:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="label">Walk-forward universe calibration · {marketGroup.toUpperCase()}</div>
                <p className="m-0 mt-1 font-mono text-[9px] text-muted">
                  Chronological folds compare simulated TP/SL probabilities with realized first-touch outcomes; Benjamini-Hochberg FDR across instruments. Unavailable providers stay UNAVAILABLE.
                </p>
              </div>
              <div className="flex gap-1">
                <button type="button" onClick={() => void runUniverseValidation()} disabled={universeLoading} className="rounded-sm border border-aqua/50 bg-aqua/10 px-3 py-1.5 font-mono text-[10px] text-aqua uppercase disabled:opacity-50">
                  {universeLoading ? "Validating…" : "Validate verified instruments"}
                </button>
                {(["json", "csv", "pdf"] as const).map((fmt) => (
                  <button key={fmt} type="button" onClick={() => void exportUniverse(fmt)} disabled={!universeResult} className="rounded-sm border border-line-bright px-2 py-1.5 font-mono text-[9px] text-muted uppercase disabled:opacity-40">
                    {fmt}
                  </button>
                ))}
              </div>
            </div>
            {universeResult ? (
              <>
                <div className="font-mono text-[9px] text-muted">
                  validated {String(universeResult.instruments_validated)} / requested {String(universeResult.instruments_requested)} · unvalidated {String(universeResult.instruments_unvalidated ?? 0)} · unavailable {String(universeResult.instruments_unavailable)} · FDR discoveries {String((universeResult.multiple_testing_control as Record<string, unknown>)?.discoveries ?? 0)} ({String((universeResult.multiple_testing_control as Record<string, unknown>)?.tests_entered ?? 0)} in / {String((universeResult.multiple_testing_control as Record<string, unknown>)?.tests_excluded ?? 0)} excluded) · {universeResult.multiple_testing_control && Array.isArray((universeResult.multiple_testing_control as Record<string, unknown>).p_value_methods) ? `methods ${((universeResult.multiple_testing_control as Record<string, unknown>).p_value_methods as string[]).join(", ")}` : ""}
                  {universeResult.coverage ? ` · excluded ${String((universeResult.coverage as Record<string, unknown>).instruments_excluded ?? 0)} · insufficient ${String((universeResult.coverage as Record<string, unknown>).instruments_insufficient_data ?? 0)} · OOS ${String((universeResult.coverage as Record<string, unknown>).instruments_successful_oos ?? 0)}` : ""}
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full font-mono text-[9px]">
                    <thead><tr className="text-left text-muted uppercase"><th className="py-1">Symbol</th><th>Status</th><th>Sim TP</th><th>Real TP</th><th>Sim SL</th><th>Real SL</th><th>Turnover</th><th>Cost USD</th><th>Provider</th></tr></thead>
                    <tbody>
                      {((universeResult.instruments as Array<Record<string, unknown>>) ?? []).map((row, index) => {
                        const cap = row.turnover_capacity as Record<string, number> | undefined;
                        const prov = row.provenance as Record<string, unknown> | undefined;
                        const fdrTests = (row.fdr_tests as Array<Record<string, unknown>> | undefined) ?? [];
                        const method = fdrTests.find((t) => t.method)?.method;
                        return (
                          <tr key={`${String(row.symbol)}-${index}`} className="border-t border-line/60">
                            <td className="py-1 text-ink">{String(row.symbol)}</td>
                            <td className={row.status === "VALIDATED" ? "text-mint" : "text-amber"}>
                              {String(row.status)}{row.reason ? ` · ${String(row.reason)}` : ""}
                              {fdrTests.length ? ` · p=${fdrTests.map((t) => (t.p_value === null || t.p_value === undefined ? "UNAVAILABLE" : Number(t.p_value).toFixed(4))).join("/")} q=${fdrTests.map((t) => (t.q_value === null || t.q_value === undefined ? "excluded" : Number(t.q_value).toFixed(4))).join("/")}${method ? ` [${String(method)}]` : ""}` : ""}
                            </td>
                            <td>{row.simulated_tp_probability !== undefined ? Number(row.simulated_tp_probability).toFixed(3) : "—"}</td>
                            <td>{row.realized_tp_rate !== undefined ? Number(row.realized_tp_rate).toFixed(3) : "—"}</td>
                            <td>{row.simulated_sl_probability !== undefined ? Number(row.simulated_sl_probability).toFixed(3) : "—"}</td>
                            <td>{row.realized_sl_rate !== undefined ? Number(row.realized_sl_rate).toFixed(3) : "—"}</td>
                            <td>{cap ? cap.turnover.toFixed(2) : "—"}</td>
                            <td>{cap ? cap.transaction_cost_usd.toFixed(2) : "—"}</td>
                            <td className="text-muted">{String(prov?.provider ?? row.reason ?? "—")}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </>
            ) : null}
          </div>
        </section>
      ) : tab === "quant_concepts" ? (
        <section className="grid grid-cols-1 gap-3 lg:grid-cols-[280px_minmax(0,1fr)]">
          <div className="panel rounded-sm p-3">
            <div className="label mb-2">12 core concepts</div>
            <div className="space-y-1">
              {concepts.map((item) => (
                <button
                  key={item.slug}
                  type="button"
                  onClick={() => setConceptSlug(item.slug)}
                  className={`block w-full rounded-sm border px-2 py-1.5 text-left font-mono text-[10px] ${
                    conceptSlug === item.slug ? "border-iris bg-iris/10 text-iris-bright" : "border-line text-muted hover:text-ink"
                  }`}
                >
                  {item.title}
                </button>
              ))}
              {concepts.length === 0 ? <p className="font-mono text-[10px] text-rose">Concept catalog unavailable.</p> : null}
            </div>
          </div>
          <div className="space-y-3">
            {concept && typeof concept === "object" ? (
              <>
                <div className="panel rounded-sm p-4 space-y-2">
                  <div className="label text-iris">Formula</div>
                  <div className="font-mono text-xs text-ink">{String((concept as Record<string, unknown>).formula ?? "")}</div>
                  <div className="label pt-2">Plain language</div>
                  <p className="text-xs text-secondary">{String((concept as Record<string, unknown>).plain_language ?? "")}</p>
                </div>
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  <div className="panel rounded-sm p-3">
                    <div className="label mb-1">Assumptions &amp; limitations</div>
                    <ul className="list-disc pl-4 text-[11px] text-muted">
                      {((concept as Record<string, unknown>).assumptions as string[] ?? []).map((x) => <li key={x}>{x}</li>)}
                      {((concept as Record<string, unknown>).limitations as string[] ?? []).map((x) => <li key={`l-${x}`}>{x}</li>)}
                    </ul>
                  </div>
                  <div className="panel rounded-sm p-3">
                    <div className="label mb-1">Worked example (illustrative)</div>
                    <pre className="max-h-64 overflow-auto font-mono text-[10px] text-ink">{JSON.stringify((concept as Record<string, unknown>).worked_example ?? {}, null, 2)}</pre>
                  </div>
                </div>
                {conceptChart ? <LineChart values={conceptChart} title="Illustrative example series" /> : null}
              </>
            ) : <p className="font-mono text-[10px] text-muted">Loading concept…</p>}
          </div>
        </section>
      ) : (
        <section className="grid grid-cols-1 gap-3 lg:grid-cols-[380px_minmax(0,1fr)]">
          <div className="panel rounded-sm p-3 space-y-2">
            <div className="label">Parameters (JSON)</div>
            <textarea
              value={paramsText}
              onChange={(e) => setParamsText(e.target.value)}
              rows={14}
              aria-label="Research parameters JSON"
              className="w-full rounded-sm border border-line bg-void p-2 font-mono text-[10px] text-ink outline-none focus:border-aqua"
            />
            <div className="label">Provenance (JSON)</div>
            <textarea
              value={provenanceText}
              onChange={(e) => setProvenanceText(e.target.value)}
              rows={6}
              aria-label="Data provenance JSON"
              className="w-full rounded-sm border border-line bg-void p-2 font-mono text-[10px] text-ink outline-none focus:border-aqua"
            />
            <div className="flex gap-2">
              <button type="button" onClick={() => void run()} disabled={loading} className="flex-1 rounded-sm border border-iris bg-iris/15 py-1.5 font-mono text-[10px] font-bold text-iris-bright uppercase disabled:opacity-50">
                {loading ? "Computing…" : "Run validated research"}
              </button>
              <div className="flex gap-1">
                {(["json", "csv", "pdf"] as const).map((fmt) => (
                  <button key={fmt} type="button" onClick={() => void download(fmt)} disabled={!result} className="rounded-sm border border-line-bright px-2 py-1.5 font-mono text-[9px] text-muted uppercase disabled:opacity-40">
                    {fmt}
                  </button>
                ))}
              </div>
            </div>
            <p className="m-0 font-mono text-[9px] leading-relaxed text-muted">
              Provenance is validated before results are interpreted. SYNTHETIC means educational example data, never an observed market quote.
            </p>
          </div>
          <div className="space-y-3">
            {loading ? <p className="font-mono text-[10px] text-muted">Running numerical validation…</p> : null}
            {error ? <p className="font-mono text-[10px] text-rose" role="alert">{error}</p> : null}
            {!loading && !error && !result ? <p className="font-mono text-[10px] text-muted">Choose parameters and run a research calculation.</p> : null}
            {result && typeof result === "object" ? (
              <>
                {chartSeries ? <LineChart values={chartSeries} title={`${active.label} · computed series`} /> : null}
                {Array.isArray((result as Record<string, unknown>).independent_model_comparisons)
                  && ((result as Record<string, unknown>).independent_model_comparisons as unknown[]).length > 0 ? (
                  <div className="panel rounded-sm p-3">
                    <div className="label mb-2">Model comparison</div>
                    <div className="space-y-1">
                      {((result as Record<string, unknown>).independent_model_comparisons as Array<{ models: string[]; interpretation: string }>).map((item, index) => (
                        <div key={index} className="font-mono text-[10px] text-muted">
                          <span className="text-aqua">{item.models.join(" vs ")}</span> — {item.interpretation}
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}
                {Array.isArray((result as Record<string, unknown>).assumptions_and_uncertainty)
                  && ((result as Record<string, unknown>).assumptions_and_uncertainty as unknown[]).length > 0 ? (
                  <div className="panel rounded-sm p-3">
                    <div className="label mb-1">Research diagnostics · assumptions &amp; limitations</div>
                    <ul className="list-disc pl-4 text-[10px] text-muted">
                      {((result as Record<string, unknown>).assumptions_and_uncertainty as string[]).slice(0, 8).map((item, index) => (
                        <li key={index}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                <div className="panel rounded-sm p-3">
                  <div className="label mb-2">Computed result</div>
                  <pre className="max-h-[520px] overflow-auto font-mono text-[10px] text-ink">{JSON.stringify(result, null, 2)}</pre>
                </div>
              </>
            ) : null}
          </div>
        </section>
      )}
    </main>
  );
}
