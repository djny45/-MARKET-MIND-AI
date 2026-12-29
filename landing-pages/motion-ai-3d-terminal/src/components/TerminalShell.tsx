"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { LiveChartLite } from "@/components/panels/LiveChartLite";
import { LiveMicrostructure } from "@/components/panels/LiveMicrostructure";
import { PrimeCliDock } from "@/components/PrimeCliDock";
import { AgentDrawer } from "@/components/AgentDrawer";
import { AgentDirectory } from "@/components/panels/AgentDirectory";
import { AgentResults } from "@/components/panels/AgentResults";
import { SignalFeed } from "@/components/panels/SignalFeed";
import { Suite2027 } from "@/components/panels/Suite2027";
import { TradeDesk } from "@/components/panels/TradeDesk";
import { useDerivedSignals } from "@/lib/api/hooks";
import { type MarketKey } from "@/lib/market";
import type { InstrumentView, MarketSnapshot, SignalView } from "@/lib/types";
import type { BackendSnapshot } from "@/lib/marketMindAdapter";
import type { AgentTelemetrySnapshot } from "@/lib/agentTelemetry";
import { FiveMarketQuotes } from "@/components/FiveMarketQuotes";
import type { ResearchBarsResult } from "@/lib/researchBars";
import { deriveConnection, normalizeFiveMarketPayload, quotesToInstruments, usableQuotes, type FiveMarketData, type FiveMarketQuote } from "@/lib/quoteState";
import { listTemplateWorkers, workerToAgentView } from "@/lib/agentRegistry";
import { deriveAgentViews, deriveThresholdCrosses, sessionSignalIncrements } from "@/lib/agentRuntime";
import type { AgentView } from "@/lib/types";

const CLOCKS = [
  { label: "NEW YORK", zone: "America/New_York" },
  { label: "MUMBAI", zone: "Asia/Kolkata" },
  { label: "LONDON", zone: "Europe/London" },
];

function formatZone(date: Date, zone: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: zone,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date);
}

export function TerminalShell({ initialSnapshot, unavailableReason: unavailableReasonProp = null }: { initialSnapshot: MarketSnapshot; unavailableReason?: string | null }) {
  const [snapshot, setSnapshot] = useState<MarketSnapshot>(initialSnapshot);
  // Derived from the live payload so a refresh/recovery that changes the
  // database state also changes the banner and footer — never stale labels.
  const [unavailableReason, setUnavailableReason] = useState<string | null>(unavailableReasonProp ?? null);
  const [selectedSymbol, setSelectedSymbol] = useState(
    initialSnapshot.instruments.find((item) => item.market === "gold")?.symbol ??
      initialSnapshot.instruments[0]?.symbol ??
      "",
  );
  const [selectedMarket, setSelectedMarket] = useState<MarketKey>("gold");
  const [scanning, setScanning] = useState(false);
  const [autoScan, setAutoScan] = useState(false);
  const [drawerAgent, setDrawerAgent] = useState<number | null>(null);
  const [now, setNow] = useState<Date | null>(null);
  const [connection, setConnection] = useState<"available" | "stale" | "offline" | "unavailable">("unavailable");
  const [backend, setBackend] = useState<BackendSnapshot | null>(null);
  const [agentTelemetry, setAgentTelemetry] = useState<AgentTelemetrySnapshot | null>(null);
  const [fiveMarket, setFiveMarket] = useState<FiveMarketData | null>(null);
  const [fiveMarketFailed, setFiveMarketFailed] = useState(false);
  const [agentTemplateTotal, setAgentTemplateTotal] = useState<number | null>(null);
  const [researchBars, setResearchBars] = useState<ResearchBarsResult | null>(null);
  const scanningRef = useRef(false);

  // ——— Derived live agent runtime (client-side, honest provenance) ———
  // The 550 template profiles are deterministic; their *live* status is a
  // pure transform of the verified five-market quotes actually received.
  // Session state (previous quotes + observed threshold-cross counts) lives
  // in one useState and is updated only inside the poll/decay callbacks —
  // never synchronously inside an effect body, and never via refs during
  // render (react-hooks/set-state-in-effect, react-hooks/refs).
  const templateAgents = useMemo<AgentView[]>(() => listTemplateWorkers().map(workerToAgentView), []);
  const allMarketQuotes = useMemo<FiveMarketQuote[]>(
    () => fiveMarket?.markets.flatMap((m) => m.quotes) ?? [],
    [fiveMarket],
  );
  type AgentSession = { prevQuotes: FiveMarketQuote[]; signals: Map<number, number>; tick: number };
  const [agentSession, setAgentSession] = useState<AgentSession | null>(null);

  // Statuses decay with quote age (active -> scanning), so re-tick on a timer.
  useEffect(() => {
    if (!fiveMarket) return;
    const timer = setInterval(() => {
      setAgentSession((session) => (session ? { ...session, tick: Date.now() } : session));
    }, 15_000);
    return () => clearInterval(timer);
  }, [fiveMarket]);

  const derivedAgents = useMemo<AgentView[] | null>(() => {
    if (!fiveMarket || !agentSession) return null;
    return deriveAgentViews(templateAgents, allMarketQuotes, agentSession.tick, agentSession.signals);
  }, [templateAgents, allMarketQuotes, agentSession, fiveMarket]);

  const usableMarketQuotes = useMemo(() => usableQuotes(fiveMarket), [fiveMarket]);
  const displayInstruments = useMemo(
    () => (snapshot.instruments.length > 0 ? snapshot.instruments : quotesToInstruments(usableMarketQuotes)),
    [snapshot.instruments, usableMarketQuotes],
  );
  const marketConnection = deriveConnection({
    usableCount: usableMarketQuotes.length,
    fiveMarketFetchFailed: fiveMarketFailed,
    snapshotUnavailable: unavailableReason !== null,
  });
  const selectedInstrument = useMemo(
    // Default the center stage to a symbol the live chart/L2 providers
    // actually support (Binance public crypto feeds); otherwise the landing
    // view opens on an unsupported instrument and renders error panels.
    () =>
      displayInstruments.find((item) => item.symbol === selectedSymbol) ??
      displayInstruments.find((item) => item.market === "crypto") ??
      displayInstruments[0],
    [selectedSymbol, displayInstruments],
  );

  useEffect(() => {
    const initial = setTimeout(() => setNow(new Date()), 0);
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => {
      clearTimeout(initial);
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();

    const poll = async () => {
      try {
        const response = await fetch("/api/market", { signal: controller.signal, cache: "no-store" });
        const payload = (await response.json()) as MarketSnapshot & { unavailable?: boolean; reason?: string | null };
        if (cancelled) return;
        setSnapshot(payload);
        setUnavailableReason(payload.unavailable ? (payload.reason ?? "Market data unavailable") : null);
        setConnection(payload.unavailable || payload.dataOrigin === "provider-unavailable" ? "unavailable" : "available");
      } catch (error) {
        if ((error as Error).name === "AbortError" || cancelled) return;
        setConnection((current) => (current === "available" ? "stale" : "offline"));
      }
    };

    const timer = setInterval(poll, 3500);
    return () => {
      cancelled = true;
      controller.abort();
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    const check = async () => {
      try {
        const response = await fetch("/api/backend", {
          signal: controller.signal,
          cache: "no-store",
        });
        if (response.ok && !cancelled) {
          setBackend((await response.json()) as BackendSnapshot);
        }
      } catch {
        /* backend status is informational; never break the terminal */
      }
    };
    void check();
    const timer = setInterval(() => void check(), 30_000);
    return () => {
      cancelled = true;
      controller.abort();
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    const check = async () => {
      try {
        const response = await fetch(
          "/api/research-bars?symbols=BTCUSD,ETHUSD,SOLUSD,BNBUSD&interval=4h",
          { signal: controller.signal, cache: "no-store" },
        );
        if (response.ok && !cancelled) {
          setResearchBars((await response.json()) as ResearchBarsResult);
        }
      } catch {
        /* optional research feed; never break the terminal */
      }
    };
    void check();
    const timer = setInterval(() => void check(), 30_000);
    return () => {
      cancelled = true;
      controller.abort();
      clearInterval(timer);
    };
  }, []);


  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    const check = async () => {
      try {
        const response = await fetch("/api/five-market", { signal: controller.signal, cache: "no-store" });
        if (!response.ok) throw new Error(`five-market HTTP ${response.status}`);
        const payload = await response.json();
        if (!cancelled) {
          const normalized = normalizeFiveMarketPayload(payload);
          const quotes = normalized.markets.flatMap((m) => m.quotes);
          setFiveMarket(normalized);
          setFiveMarketFailed(false);
          // Real threshold-cross events observed between consecutive verified
          // updates: accumulate per-agent signal counts inside the poll
          // callback (event-handler context), never inside an effect body.
          setAgentSession((session) => {
            const signals = session ? new Map(session.signals) : new Map<number, number>();
            const crossed = deriveThresholdCrosses(session?.prevQuotes ?? [], quotes);
            if (crossed.size > 0) {
              for (const [id, inc] of sessionSignalIncrements(templateAgents, crossed)) {
                signals.set(id, (signals.get(id) ?? 0) + inc);
              }
            }
            return { prevQuotes: quotes, signals, tick: Date.now() };
          });
        }
      } catch (error) {
        if ((error as Error).name === "AbortError" || cancelled) return;
        setFiveMarketFailed(true);
      }
    };
    void check();
    const timer = setInterval(() => void check(), 60_000);
    return () => {
      cancelled = true;
      controller.abort();
      clearInterval(timer);
    };
  }, [templateAgents]);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    const checkTelemetry = async () => {
      try {
        const response = await fetch("/api/agents/telemetry?limit=550", {
          signal: controller.signal,
          cache: "no-store",
        });
        if (response.ok && !cancelled) {
          setAgentTelemetry((await response.json()) as AgentTelemetrySnapshot);
        }
      } catch {
        /* fail closed: keep unavailable state */
      }
    };
    void checkTelemetry();
    const timer = setInterval(() => void checkTelemetry(), 15_000);
    return () => {
      cancelled = true;
      controller.abort();
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    const check = async () => {
      try {
        const response = await fetch("/api/agents?page=1&perPage=1", { signal: controller.signal, cache: "no-store" });
        if (!response.ok || cancelled) return;
        const payload = await response.json();
        if (typeof payload?.total === "number") setAgentTemplateTotal(payload.total);
      } catch {
        /* informational pill only; never break the terminal */
      }
    };
    void check();
    const timer = setInterval(() => void check(), 30_000);
    return () => {
      cancelled = true;
      controller.abort();
      clearInterval(timer);
    };
  }, []);

  const runScan = useCallback(async () => {
    if (scanningRef.current || unavailableReason !== null) return;
    scanningRef.current = true;
    setScanning(true);
    try {
      const response = await fetch("/api/scan", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ count: 3 }),
      });
      if (!response.ok) throw new Error("scan failed");
      const payload = (await response.json()) as { signals: SignalView[]; consensus: MarketSnapshot["consensus"] };
      setSnapshot((previous) => ({
        ...previous,
        signals: [...payload.signals, ...previous.signals].slice(0, 24),
        consensus: payload.consensus.length > 0 ? payload.consensus : previous.consensus,
        asOf: new Date().toISOString(),
      }));
      setConnection("unavailable");
    } catch (error) {
      console.error(error);
    } finally {
      scanningRef.current = false;
      setScanning(false);
    }
  }, [unavailableReason]);

  const scanRef = useRef(runScan);

  useEffect(() => {
    scanRef.current = runScan;
  }, [runScan]);

  useEffect(() => {
    if (!autoScan || unavailableReason !== null) return;
    const timer = setInterval(() => {
      void scanRef.current();
    }, 11_000);
    return () => clearInterval(timer);
  }, [autoScan, unavailableReason]);

  const handleSelectInstrument = useCallback((instrument: InstrumentView) => {
    setSelectedSymbol(instrument.symbol);
    setSelectedMarket(instrument.market);
  }, []);

  const handleMarketChange = useCallback(
    (market: MarketKey) => {
      setSelectedMarket(market);
      const instrument = snapshot.instruments.find((item) => item.market === market);
      if (instrument) setSelectedSymbol(instrument.symbol);
    },
    [snapshot.instruments],
  );

  const sessionStatus = snapshot.sessions;
  const activeSessions = sessionStatus.filter((session) => session.status === "open").length;

  const derivedSignals = useDerivedSignals();
  const liveSignals = useMemo<SignalView[]>(() => (derivedSignals.data?.data ?? []).map((signal) => ({
    id: signal.id,
    symbol: signal.symbol,
    market: signal.market as SignalView["market"],
    direction: signal.direction,
    confidence: signal.confidence,
    timeframe: signal.timeframe,
    rationale: `${signal.label}: ${signal.rationale}`,
    entry: signal.entry ?? 0,
    target: signal.target ?? signal.entry ?? 0,
    stop: signal.stop ?? signal.entry ?? 0,
    createdAt: signal.createdAt,
    agentId: 0,
    codename: "PUBLIC DATA DERIVATION",
    role: "research signal",
    focus: "crypto",
    accuracy: null,
    status: "template",
  })), [derivedSignals.data]);

  const [scenarios, setScenarios] = useState<ScenarioLog[]>([]);

  const logScenario = useCallback((scenario: Omit<ScenarioLog, "id" | "at">) => {
    setScenarios((prev) => [
      { ...scenario, id: prev.length + 1, at: new Date().toISOString() },
      ...prev,
    ]);
  }, []);

  const connectionColor =
    marketConnection === "offline" || marketConnection === "unavailable" ? "#F23645"
    : marketConnection === "stale" ? "#f59e0b" : "#089981";

  return (
    <div className="relative min-h-screen pb-16">
      {/* 1. TOP SOVEREIGN PRIME COMMAND BAR */}
      <header className="prime-topbar">
        <div className="topbar-left">
          <div className="prime-crest mono">
            <span className="pulse-dot" style={{ background: connectionColor, boxShadow: `0 0 8px ${connectionColor}` }} aria-hidden="true" />
            <span>AETHER {"//"} SOVEREIGN PRIME</span>
          </div>
          <button
            type="button"
            className={`engine-toggle mono${autoScan ? "" : " standby"}`}
            onClick={() => setAutoScan((value) => !value)}
            aria-pressed={autoScan}
            title="Toggles automatic research scanning only. Never executes orders."
          >
            <span>RESEARCH ENGINE: {autoScan ? "AUTO-SCAN ON" : "MANUAL"}</span>
          </button>
          <div className="colocation-strip mono">
            <span className="text-ink">
              UTC {now ? formatZone(now, "UTC") : "--:--:--"} | IST {now ? formatZone(now, "Asia/Kolkata") : "--:--:--"}
            </span>
            <span className="text-muted">|</span>
            <span>BACKEND: <strong style={{ color: backend?.status === "connected" || backend?.status === "direct" ? "#089981" : "#f59e0b" }}>{(backend?.status ?? "checking").toUpperCase()}</strong></span>
            <span className="text-muted">|</span>
            <span>SUPERVISOR: <strong style={{ color: agentTelemetry?.telemetryStatus === "AVAILABLE" ? "#089981" : agentTelemetry?.telemetryStatus === "STALE" ? "#f59e0b" : "#94a3b8" }}>{agentTelemetry?.telemetryStatus ?? "UNAVAILABLE"}</strong></span>
          </div>
        </div>
        <div className="prime-kpis mono">
          <div className="kpi-box"><span className="kpi-label">Verified quotes</span><span className="kpi-num">{usableMarketQuotes.length}</span></div>
          <div className="kpi-box"><span className="kpi-label">Agent templates</span><span className="kpi-num">{agentTemplateTotal ?? snapshot.agents.total}</span></div>
          <div className="kpi-box"><span className="kpi-label">Sessions open</span><span className="kpi-num">{activeSessions}/4</span></div>
          <button type="button" onClick={runScan} disabled={scanning || unavailableReason !== null} className="btn-prime" style={{ borderColor: "rgba(245,158,11,.5)", color: "#fbbf24" }}>
            {scanning ? "CHECKING…" : "REFRESH RESEARCH"}
          </button>
        </div>
      </header>

      {/* 2. MULTI-ASSET WATCHLIST RIBBON */}
      <div className="watchlist-bar">
        <div className="watchlist-scroll mono" role="list" aria-label="Instrument watchlist">
          {displayInstruments.slice(0, 24).map((item) => (
            <button
              key={item.id}
              type="button"
              role="listitem"
              onClick={() => handleSelectInstrument(item)}
              className={`tick-chip${item.symbol === selectedInstrument?.symbol ? " active" : ""}`}
              title={`${item.name} · ${item.market}`}
            >
              <span className="asset-badge">{item.market.toUpperCase()}</span>
              <span className="font-bold">{item.symbol}</span>
              <span className="tabular-nums">{item.price ? item.price.toLocaleString(undefined, { maximumFractionDigits: item.decimals }) : "—"}</span>
              <span className="tabular-nums" style={{ color: item.changePct >= 0 ? "#089981" : "#F23645" }}>
                {item.price ? `${item.changePct >= 0 ? "+" : ""}${item.changePct.toFixed(2)}%` : ""}
              </span>
            </button>
          ))}
          {displayInstruments.length === 0 ? <span className="font-mono text-[10px] text-muted">NO VERIFIED INSTRUMENTS</span> : null}
        </div>
        <span className="hidden font-mono text-[9px] tracking-[0.14em] text-muted uppercase md:inline">research only · no routing</span>
      </div>

      {unavailableReason !== null && usableMarketQuotes.length === 0 ? (
        <div role="status" className="border-b border-amber-400/30 bg-amber-400/10 px-3 py-2 text-center font-mono text-[9px] uppercase tracking-[0.14em] text-amber-200">
          market data unavailable · {unavailableReason} · no values published
        </div>
      ) : null}

      {/* 3. MAIN WORKSPACE — Bloomberg-style dense grid */}
      <div className="bloom-workspace grid grid-cols-[minmax(260px,320px)_minmax(0,1fr)_minmax(260px,320px)] gap-2">
        {/* Left rail: status, agent results, research desk */}
        <div className="bloom-rail flex flex-col gap-2">
          <CircuitBreakers
            backendStatus={backend?.status ?? null}
            marketConnection={marketConnection}
            agentTemplateTotal={agentTemplateTotal}
            quotesUsable={usableMarketQuotes.length}
            barsAvailable={researchBars?.available ?? null}
          />
          <AgentResults agents={derivedAgents} onOpenAgent={setDrawerAgent} total={snapshot.agents.total} />
          <ResearchDesk instruments={displayInstruments} selectedSymbol={selectedInstrument?.symbol ?? ""} onLog={logScenario} />
          <ScenarioList scenarios={scenarios} instruments={displayInstruments} />
        </div>

        {/* Center: chart stage + L2 + trade desk */}
        <div className="bloom-center flex flex-col gap-2">
          <section className="footprint-stage" aria-label="Price chart stage">
            <div className="stage-top-hud mono">
              <span className="font-bold tracking-[0.08em]">{selectedInstrument?.symbol ?? "—"} · PRICE CHART</span>
              <span className="text-muted">SOURCE: {researchBars?.available ? "D1 HISTORY" : "DIRECT/BACKEND"} · {now ? `${formatZone(now, "UTC")} UTC` : ""}</span>
            </div>
            <LiveChartLite symbol={selectedInstrument?.symbol ?? "BTCUSD"} interval="4h" />
            <LiveMicrostructure symbol={selectedInstrument?.symbol ?? "BTCUSD"} />
            <div className="stage-bottom-hud mono">
              <span className="text-muted">HISTORICAL BARS · NOT LIVE EXECUTION FEED</span>
              <span style={{ color: connectionColor }}>{marketConnection === "unavailable" || marketConnection === "offline" ? "FEED UNAVAILABLE" : marketConnection === "stale" ? "FEED STALE" : "FEED AVAILABLE"}</span>
            </div>
          </section>
          <TradeDesk quotes={allMarketQuotes} selectedSymbol={selectedInstrument?.symbol ?? "BTCUSD"} agents={derivedAgents} />
        </div>

        {/* Right rail: agent directory + signal feed */}
        <div className="bloom-rail flex flex-col gap-2">
          <AgentDirectory onOpenAgent={setDrawerAgent} agentTotal={snapshot.agents.total} agents={derivedAgents ?? undefined} telemetry={agentTelemetry} />
          <SignalFeed
            signals={liveSignals}
            onOpenAgent={setDrawerAgent}
            onScan={() => { void derivedSignals.refetch(); }}
            scanning={derivedSignals.isFetching}
            autoScan={autoScan}
            onToggleAutoScan={() => setAutoScan((value) => !value)}
            unavailable={false}
          />
        </div>
      </div>

      <Suite2027
        quotes={allMarketQuotes}
        selectedSymbol={selectedInstrument?.symbol ?? ""}
        onSelectSymbol={setSelectedSymbol}
      />

      <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-line/60 py-3 font-mono text-[8.5px] tracking-[0.12em] text-muted/70 uppercase">
        <span>
          AETHER // Sovereign Prime · MARKET-MIND-AI · {usableMarketQuotes.length > 0 || unavailableReason === null ? "provider observations" : "market data unavailable"} · research only — no order execution, no broker routing
        </span>
        <span className="flex items-center gap-2">
          <span className="text-mint/80">{usableMarketQuotes.length > 0 ? `${usableMarketQuotes.length} verified provider quotes` : "provider connection unavailable"}</span>
          <span className="text-line-bright">/</span>
          <span className="text-aqua/80">{snapshot.agents.totalSignals > 0 ? `${snapshot.agents.totalSignals.toLocaleString()} signals logged` : "no verified signal records"}</span>
        </span>
      </footer>

      <PrimeCliDock />
      <AgentDrawer agentId={drawerAgent} onClose={() => setDrawerAgent(null)} />
    </div>
  );
}

type ScenarioLog = {
  id: number;
  symbol: string;
  side: "long" | "short";
  units: number;
  entry: number | null;
  at: string;
};

function ResearchDesk({
  instruments,
  selectedSymbol,
  onLog,
}: {
  instruments: InstrumentView[];
  selectedSymbol: string;
  onLog: (scenario: Omit<ScenarioLog, "id" | "at">) => void;
}) {
  const [symbol, setSymbol] = useState(selectedSymbol || instruments[0]?.symbol || "BTCUSD");
  const [units, setUnits] = useState("1");
  const instrument = instruments.find((item) => item.symbol === symbol);
  const parsedUnits = Number(units);
  const submit = (nextSide: "long" | "short") => {
    onLog({
      symbol,
      side: nextSide,
      units: Number.isFinite(parsedUnits) && parsedUnits > 0 ? parsedUnits : 1,
      entry: instrument?.price && instrument.price > 0 ? instrument.price : null,
    });
  };
  return (
    <section className="inst-panel" aria-label="Research scenario desk">
      <div className="inst-head">
        <span className="inst-title mono">Research Scenario Desk</span>
        <span className="mono text-[8.5px] tracking-[0.14em] text-muted uppercase">hypothetical · not routed</span>
      </div>
      <div className="inst-body">
        <div className="sor-form-grid">
          <div className="field-group">
            <label className="field-lbl mono" htmlFor="desk-symbol">Instrument</label>
            <select id="desk-symbol" className="prime-select mono" value={symbol} onChange={(e) => setSymbol(e.target.value)}>
              {instruments.map((item) => (
                <option key={item.id} value={item.symbol}>{item.symbol}</option>
              ))}
            </select>
          </div>
          <div className="field-group">
            <label className="field-lbl mono" htmlFor="desk-units">Research units</label>
            <input id="desk-units" className="prime-input mono" inputMode="decimal" value={units} onChange={(e) => setUnits(e.target.value)} />
          </div>
        </div>
        <div className="sor-exec-row">
          <button type="button" className="btn-prime btn-buy mono" onClick={() => submit("long")}>LOG LONG SCENARIO</button>
          <button type="button" className="btn-prime btn-sell mono" onClick={() => submit("short")}>LOG SHORT SCENARIO</button>
          <div className="sor-route-banner mono"><span>ROUTE</span><span style={{ color: "#fbbf24" }}>LOCAL LOG ONLY</span></div>
        </div>
        <p className="m-0 font-mono text-[9px] leading-relaxed text-muted">
          Scenarios are recorded in this browser session for research review. Nothing is sent to a broker; no orders exist.
        </p>
      </div>
    </section>
  );
}

function ScenarioList({ scenarios, instruments }: { scenarios: ScenarioLog[]; instruments: InstrumentView[] }) {
  return (
    <section className="inst-panel" aria-label="Tracked research scenarios">
      <div className="inst-head">
        <span className="inst-title mono">Tracked Scenarios</span>
        <span className="mono text-[8.5px] tracking-[0.14em] text-muted uppercase">{scenarios.length} logged</span>
      </div>
      <div className="inst-body">
        {scenarios.length === 0 ? (
          <p className="m-0 text-[10.5px] text-muted">No scenarios logged yet — log one from the research desk above.</p>
        ) : (
          <div className="positions-scroll mono">
            {scenarios.map((scenario) => {
              const current = instruments.find((item) => item.symbol === scenario.symbol)?.price ?? null;
              const deltaPct = scenario.entry && current
                ? ((current - scenario.entry) / scenario.entry) * 100 * (scenario.side === "long" ? 1 : -1)
                : null;
              const fillPct = deltaPct === null ? 0 : Math.min(66, Math.abs(deltaPct) * 13);
              return (
                <div key={scenario.id} className={`pos-item${scenario.side === "short" ? " short" : ""}`}>
                  <div className="flex items-center justify-between">
                    <span className="font-bold">{scenario.symbol} · {scenario.side.toUpperCase()}</span>
                    <span className="text-muted">{scenario.units}u @ {scenario.entry ?? "—"}</span>
                  </div>
                  <div className="bracket-track" aria-hidden="true">
                    <span className="bracket-zero" />
                    {deltaPct !== null ? (
                      <span
                        className="bracket-fill"
                        style={{
                          left: deltaPct >= 0 ? "34%" : `${34 - fillPct}%`,
                          width: `${fillPct}%`,
                          background: deltaPct >= 0 ? "#089981" : "#F23645",
                        }}
                      />
                    ) : null}
                  </div>
                  <div className="flex items-center justify-between text-muted">
                    <span>now {current ?? "—"}</span>
                    <span style={{ color: deltaPct === null ? undefined : deltaPct >= 0 ? "#089981" : "#F23645" }}>
                      {deltaPct === null ? "no live mark" : `${deltaPct >= 0 ? "+" : ""}${deltaPct.toFixed(2)}% hypothetical`}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}

function CircuitBreakers({
  backendStatus,
  marketConnection,
  agentTemplateTotal,
  quotesUsable,
  barsAvailable,
}: {
  backendStatus: string | null;
  marketConnection: string;
  agentTemplateTotal: number | null;
  quotesUsable: number;
  barsAvailable: boolean | null;
}) {
  const rows: Array<{ label: string; state: string; ok: boolean | null }> = [
    { label: "DATA FEED", state: marketConnection.toUpperCase(), ok: marketConnection === "available" },
    { label: "RESEARCH BACKEND", state: (backendStatus ?? "checking").toUpperCase(), ok: backendStatus === "connected" || backendStatus === "direct" },
    { label: "D1 HISTORY STORE", state: barsAvailable === null ? "UNKNOWN" : barsAvailable ? "AVAILABLE" : "UNAVAILABLE", ok: barsAvailable },
    { label: "AGENT TEMPLATES", state: agentTemplateTotal ? `${agentTemplateTotal} REGISTERED` : "UNAVAILABLE", ok: agentTemplateTotal !== null && agentTemplateTotal > 0 },
    { label: "VERIFIED QUOTES", state: quotesUsable > 0 ? `${quotesUsable} LIVE` : "NONE", ok: quotesUsable > 0 },
  ];
  return (
    <section className="inst-panel" aria-label="System status breakers">
      <div className="inst-head"><span className="inst-title mono">System Breakers</span></div>
      <div className="inst-body">
        {rows.map((row) => (
          <div key={row.label} className="cb-card mono">
            <div className="flex items-center justify-between">
              <span className="text-muted">{row.label}</span>
              <span style={{ color: row.ok ? "#089981" : row.ok === false ? "#F23645" : "#f59e0b" }}>{row.state}</span>
            </div>
          </div>
        ))}
        <p className="m-0 font-mono text-[9px] leading-relaxed text-muted">Breakers are status indicators only. No automatic trading halt is needed because no execution path exists.</p>
      </div>
    </section>
  );
}
