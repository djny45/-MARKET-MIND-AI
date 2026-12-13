"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { PriceChartPanel } from "@/components/panels/PriceChartPanel";
import { PrimeCliDock } from "@/components/PrimeCliDock";
import { AgentDrawer } from "@/components/AgentDrawer";
import { AgentDirectory } from "@/components/panels/AgentDirectory";
import { ConsensusBoard } from "@/components/panels/ConsensusBoard";
import { CoreTelemetry } from "@/components/panels/CoreTelemetry";
import { MarketStrip, TickerTape } from "@/components/panels/MarketStrip";
import { SignalFeed } from "@/components/panels/SignalFeed";
import { Watchlist } from "@/components/panels/Watchlist";
import { FOCUS_COLOR } from "@/lib/ui";
import { type MarketKey } from "@/lib/market";
import type { InstrumentView, MarketSnapshot, SignalView } from "@/lib/types";
import type { BackendSnapshot } from "@/lib/marketMindAdapter";
import { FiveMarketQuotes } from "@/components/FiveMarketQuotes";
import { IntegrationStatusPills } from "@/components/IntegrationStatusPills";
import { ResearchSkillLibrary } from "@/components/panels/ResearchSkillLibrary";
import { ResearchBarStrip } from "@/components/panels/ResearchBarStrip";
import { MarketStructureResearchPanel } from "@/components/panels/MarketStructureResearchPanel";
import type { ResearchBarsResult } from "@/lib/researchBars";
import { deriveConnection, normalizeFiveMarketPayload, quotesToInstruments, usableQuotes, type FiveMarketData } from "@/lib/quoteState";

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
  const [fiveMarket, setFiveMarket] = useState<FiveMarketData | null>(null);
  const [fiveMarketFailed, setFiveMarketFailed] = useState(false);
  const [agentTemplateTotal, setAgentTemplateTotal] = useState<number | null>(null);
  const [researchBars, setResearchBars] = useState<ResearchBarsResult | null>(null);
  const scanningRef = useRef(false);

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
    () => displayInstruments.find((item) => item.symbol === selectedSymbol) ?? displayInstruments[0],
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
          setFiveMarket(normalizeFiveMarketPayload(payload));
          setFiveMarketFailed(false);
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

  return (
    <div className="relative min-h-screen pb-14">
      <header className="sticky top-0 z-40 border-b border-line/80 bg-void/90 backdrop-blur-xl">
        <div className="mx-auto max-w-[1720px] px-3 lg:px-5">
          <div className="flex items-center gap-3 py-2">
            <div className="flex items-center gap-2.5">
              <span className="relative grid h-9 w-9 place-items-center">
                <svg viewBox="0 0 40 40" className="h-9 w-9">
                  <defs>
                    <linearGradient id="logo-iris" x1="0" y1="0" x2="1" y2="1">
                      <stop offset="0%" stopColor="#38bdf8" />
                      <stop offset="100%" stopColor="#10b981" />
                    </linearGradient>
                  </defs>
                  <path d="M20 2 L35 11 L35 29 L20 38 L5 29 L5 11 Z" fill="none" stroke="url(#logo-iris)" strokeWidth="1.2" />
                  <path d="M20 9 L29 14.5 L29 25.5 L20 31 L11 25.5 L11 14.5 Z" fill="rgba(56,189,248,0.12)" stroke="rgba(56,189,248,0.5)" strokeWidth="0.8" />
                  <circle cx="20" cy="20" r="3" fill="#38bdf8" />
                  <circle cx="20" cy="20" r="6.5" fill="none" stroke="rgba(16,185,129,0.5)" strokeWidth="0.7" />
                </svg>
                <span className="absolute inset-0 -z-10 rounded-full bg-gradient-to-br from-iris/30 to-aqua/20 blur-xl" />
              </span>
              <div>
                <h1 className="flex items-center gap-2 font-mono text-[13px] font-semibold leading-none tracking-[0.14em] text-ink uppercase">
                  <span
                    className="prime-pulse-dot"
                    style={{
                      background: marketConnection === "offline" || marketConnection === "unavailable" ? "#ef4444" : marketConnection === "stale" ? "#f59e0b" : "#10b981",
                      boxShadow: `0 0 8px ${marketConnection === "offline" || marketConnection === "unavailable" ? "#ef4444" : marketConnection === "stale" ? "#f59e0b" : "#10b981"}`,
                    }}
                    aria-hidden="true"
                  />
                  AETHER <span className="text-aqua">{"//"}</span> SOVEREIGN <span className="text-mint">PRIME</span>
                </h1>
                <p className="mt-1 hidden font-mono text-[8px] tracking-[0.2em] text-muted uppercase sm:block">
                  MARKET-MIND-AI · research terminal · no order execution
                </p>
              </div>
            </div>

            <div className="ml-2 hidden items-center gap-1.5 lg:flex">
              {CLOCKS.map((clock) => (
                <div key={clock.label} className="rounded-sm border border-line/70 bg-panel/70 px-2 py-1">
                  <div className="font-mono text-[7.5px] tracking-[0.16em] text-muted/80 uppercase">{clock.label}</div>
                  <div className="font-mono text-[10.5px] tabular-nums text-ink/85">
                    {now ? formatZone(now, clock.zone) : "--:--:--"}
                  </div>
                </div>
              ))}
            </div>

            <div className="ml-auto flex items-center gap-1.5">
              <div
                className="hidden items-center gap-1.5 rounded-sm border border-line/70 bg-panel/70 px-2 py-1 xl:flex"
                title={backend?.detail ?? "Optional MARKET-MIND-AI backend adapter"}
              >
                <span
                  className="h-1.5 w-1.5 rounded-full"
                  style={{
                    background:
                      (backend?.status === "connected" || backend?.status === "direct")
                        ? "#4ade80"
                        : backend?.status === "disabled"
                          ? "#7d8994"
                          : "#f5a400",
                  }}
                />
                <span className="font-mono text-[8.5px] tracking-[0.14em] text-muted uppercase">
                  backend {backend?.status ?? "checking"}
                </span>
              </div>
              <IntegrationStatusPills integrations={backend?.integrations} />
              <div className="hidden items-center gap-1.5 rounded-sm border border-line/70 bg-panel/70 px-2 py-1 sm:flex" title="Template profiles from the verified registry; execution records are shown only when loaded from a verified source.">
                <span className="relative flex h-1.5 w-1.5">
                  {agentTemplateTotal !== null && agentTemplateTotal > 0 ? (
                    <>
                      <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-mint opacity-70" />
                      <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-mint" />
                    </>
                  ) : (
                    <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-muted" />
                  )}
                </span>
                <span className="font-mono text-[9px] tracking-[0.12em] text-ink/80">
                  {agentTemplateTotal !== null && agentTemplateTotal > 0
                    ? `${agentTemplateTotal.toLocaleString()} AGENT TEMPLATES`
                    : unavailableReason !== null ? "AGENT DATA UNAVAILABLE" : `${snapshot.agents.total.toLocaleString()} AGENT RECORDS`}
                </span>
              </div>
              <div className="hidden items-center gap-1.5 rounded-sm border border-line/70 bg-panel/70 px-2 py-1 md:flex">
                <span
                  className="h-1.5 w-1.5 rounded-full"
                  style={{
                    background: marketConnection === "offline" || marketConnection === "unavailable" ? "#f87171" : marketConnection === "stale" ? "#fbbf24" : "#4ade80",
                    boxShadow: `0 0 8px ${marketConnection === "offline" ? "#f87171" : marketConnection === "stale" ? "#fbbf24" : "#f5a400"}`,
                  }}
                />
                <span className="font-mono text-[8.5px] tracking-[0.14em] text-muted uppercase">
                  {marketConnection === "offline" ? "offline · retrying" : marketConnection === "stale" ? "stale feed · resyncing" : marketConnection === "unavailable" ? "market data unavailable" : "provider data available"}
                </span>
              </div>
              <div className="hidden rounded-sm border border-line/70 bg-panel/70 px-2 py-1 sm:block">
                <div className="font-mono text-[7.5px] tracking-[0.16em] text-muted/80 uppercase">Sessions</div>
                <div className="font-mono text-[10.5px] tabular-nums text-iris">
                  {activeSessions}/4 <span className="text-muted/70">open</span>
                </div>
              </div>
              <button
                type="button"
                onClick={runScan}
                disabled={scanning || unavailableReason !== null}
                className="group relative overflow-hidden rounded-sm border border-iris/50 bg-gradient-to-b from-iris/20 to-iris/5 px-2.5 py-[7px] font-mono text-[9px] tracking-[0.16em] text-iris-bright uppercase transition-all hover:border-iris hover:shadow-[0_0_24px_-6px_rgba(242,196,107,0.6)] disabled:opacity-60"
              >
                {scanning ? "checking…" : "refresh research"}
              </button>
            </div>
          </div>
        </div>
        <TickerTape instruments={displayInstruments} />
      </header>

      <section aria-label="Market Mind AI overview" className="border-b-2 border-iris bg-black px-3 py-3 sm:px-5">
        <div className="mx-auto flex max-w-[1720px] flex-wrap items-center justify-between gap-x-6 gap-y-2">
          <div className="min-w-0">
            <p className="font-mono text-[13px] font-semibold tracking-[0.08em] text-ink sm:text-sm">
              Verified market prices, with source and timestamps on every quote.
            </p>
            <p className="mt-1 max-w-2xl text-[11px] leading-relaxed text-muted sm:text-xs">
              Crypto spot LIVE · equities, indices, FX and COMEX/NYMEX futures DELAYED or HISTORICAL ·
              550 specialist templates on one shared core · research only, no order execution.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1.5 rounded-sm border border-mint/30 bg-mint/10 px-2 py-1 font-mono text-[8.5px] tracking-[0.12em] text-mint uppercase" role="status">
              <span className="h-1.5 w-1.5 rounded-full bg-mint" aria-hidden="true" />
              {usableMarketQuotes.length > 0
                ? `${usableMarketQuotes.length} verified quotes${fiveMarket?.generated_at ? ` · ${fiveMarket.generated_at.slice(11, 19)} UTC` : ""}`
                : fiveMarketFailed ? "provider connection failed" : "awaiting provider quotes"}
            </span>
            {agentTemplateTotal !== null && agentTemplateTotal > 0 ? (
              <span className="inline-flex items-center rounded-sm border border-line/70 bg-panel/70 px-2 py-1 font-mono text-[8.5px] tracking-[0.12em] text-muted uppercase">
                {agentTemplateTotal.toLocaleString()} agent templates
              </span>
            ) : null}
            <a href="#terminal-main" className="inline-flex items-center rounded-sm border border-iris/50 bg-iris/10 px-2.5 py-1 font-mono text-[8.5px] tracking-[0.12em] text-iris-bright uppercase transition-colors hover:border-iris hover:bg-iris/20">
              Open terminal
            </a>
          </div>
        </div>
      </section>

      {unavailableReason !== null && usableMarketQuotes.length === 0 && (
        <div
          role="status"
          className="sticky top-[57px] z-30 border-b border-amber-400/30 bg-amber-400/10 px-3 py-2 text-center font-mono text-[9px] uppercase tracking-[0.14em] text-amber-200"
        >
          market data unavailable · {unavailableReason} · no values published
        </div>
      )}

      <main id="terminal-main" tabIndex={-1} className="mx-auto max-w-[1720px] space-y-3 px-3 py-3 lg:px-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="rounded-sm border border-iris/30 bg-iris/[0.07] px-1.5 py-[2px] font-mono text-[8.5px] tracking-[0.16em] text-iris uppercase">
              read-only research
            </span>
            <span className="font-mono text-[8.5px] tracking-[0.12em] text-muted uppercase">
              gold · silver · crude · forex · usa · india · crypto
            </span>
          </div>
          <div className="flex items-center gap-2 font-mono text-[8.5px] tracking-[0.1em] text-muted uppercase">
            <span className="hidden sm:inline">snapshot {snapshot.asOf === new Date(0).toISOString() ? "unavailable" : new Date(snapshot.asOf).toISOString().slice(11, 19) + " utc"}</span>
            <span className="text-line-bright">|</span>
            <span className="text-iris/80">market mind core v4.2.1</span>
          </div>
        </div>


        <MarketStrip
          sessions={snapshot.sessions}
          instruments={displayInstruments}
          consensus={snapshot.consensus}
          selectedMarket={selectedMarket}
          onMarketChange={handleMarketChange}
        />

        {researchBars ? <ResearchBarStrip data={researchBars} /> : null}
        {researchBars ? <MarketStructureResearchPanel data={researchBars} /> : null}

        <FiveMarketQuotes externalSnapshot={fiveMarket as any} externalFailed={fiveMarketFailed} />
        <ResearchSkillLibrary />

        <div className="grid grid-cols-12 gap-3">
          <div className="order-2 col-span-12 xl:order-1 xl:col-span-3">
            <Watchlist
              instruments={displayInstruments}
              sessions={snapshot.sessions}
              selectedSymbol={selectedInstrument?.symbol ?? ""}
              selectedMarket={selectedMarket}
              onSelect={handleSelectInstrument}
              onMarketChange={handleMarketChange}
            />
          </div>
          <div className="order-1 col-span-12 space-y-3 xl:order-2 xl:col-span-6">
            <PriceChartPanel initial={researchBars} />
            <CoreTelemetry
              stats={snapshot.agents}
              leaderboard={snapshot.leaderboard}
              signals={snapshot.signals}
              onOpenAgent={setDrawerAgent}
            />
          </div>
          <div className="order-3 col-span-12 space-y-3 xl:col-span-3">
            <ConsensusBoard consensus={snapshot.consensus} stats={snapshot.agents} focus={selectedMarket} />
            {selectedInstrument ? (
              <AssetCard instrument={selectedInstrument} onOpenDesk={() => handleMarketChange(selectedInstrument.market)} />
            ) : null}
          </div>
        </div>

        <div className="grid grid-cols-12 gap-3">
          <div className="col-span-12 lg:col-span-5">
            <SignalFeed
              signals={snapshot.signals}
              onOpenAgent={setDrawerAgent}
              onScan={runScan}
              scanning={scanning}
              autoScan={autoScan}
              onToggleAutoScan={() => setAutoScan((value) => !value)}
              unavailable={unavailableReason !== null}
            />
          </div>
          <div className="col-span-12 lg:col-span-7">
            <AgentDirectory onOpenAgent={setDrawerAgent} agentTotal={snapshot.agents.total} />
          </div>
        </div>

        <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-line/60 py-3 font-mono text-[8.5px] tracking-[0.12em] text-muted/70 uppercase">
          <span>
            market mind ai · {usableMarketQuotes.length > 0 || unavailableReason === null ? "provider observations" : "market data unavailable"} · {snapshot.agents.total > 0 ? snapshot.agents.total.toLocaleString() : "agent records unavailable"} · <span className="text-muted/70">research only</span>
          </span>
          <span className="flex items-center gap-2">
            <span className="text-mint/80">{usableMarketQuotes.length > 0 ? `${usableMarketQuotes.length} verified provider quotes` : unavailableReason !== null ? "provider connection unavailable" : "provider availability pending"}</span>
            <span className="text-line-bright">/</span>
            <span className="text-aqua/80">{snapshot.agents.totalSignals > 0 ? `${snapshot.agents.totalSignals.toLocaleString()} signals logged` : "no verified signal records"}</span>
            <span className="text-line-bright">/</span>
            <span>render: reactive 3d swarm</span>
          </span>
        </footer>
      </main>

      <PrimeCliDock />

      <AgentDrawer agentId={drawerAgent} onClose={() => setDrawerAgent(null)} />
    </div>
  );
}

function AssetCard({ instrument, onOpenDesk }: { instrument: InstrumentView; onOpenDesk: () => void }) {
  const accent = FOCUS_COLOR[instrument.market] ?? "#f5a400";
  return (
    <div className="panel overflow-hidden rounded-xl">
      <div className="flex items-center justify-between border-b border-line/70 px-3 py-2">
        <div className="flex items-center gap-1.5">
          <span className="h-3 w-[2px] rounded-full" style={{ background: accent, boxShadow: `0 0 8px ${accent}` }} />
          <span className="font-mono text-[9.5px] tracking-[0.16em] text-ink/90 uppercase">Asset reference</span>
        </div>
        <button type="button" onClick={onOpenDesk} className="font-mono text-[8px] tracking-[0.12em] uppercase" style={{ color: accent }}>
          {instrument.market} desk ↗
        </button>
      </div>
      <div className="space-y-2 px-3 py-3">
        <div>
          <div className="font-mono text-[13px] font-medium tracking-wide text-ink">{instrument.symbol}</div>
          <div className="font-mono text-[8.5px] tracking-[0.08em] text-muted uppercase">{instrument.name} · {instrument.unit}</div>
        </div>
        {instrument.price > 0 ? (
          <div className="rounded-md border border-mint/25 bg-mint/[0.06] px-3 py-3">
            <div className="font-mono text-[11px] font-semibold tracking-[0.12em] text-mint uppercase">{instrument.kind} · verified quote</div>
            <p className="mt-1 font-mono text-[13px] tabular-nums text-ink">{instrument.price.toLocaleString("en-US", { maximumFractionDigits: 6 })} {instrument.currency}</p>
            <p className="mt-1 font-mono text-[9px] leading-relaxed text-muted">Change {instrument.changePct >= 0 ? "+" : ""}{instrument.changePct.toFixed(2)}% · source-validated provider observation</p>
          </div>
        ) : (
          <>
            <div className="rounded-md border border-amber-400/25 bg-amber-400/[0.06] px-3 py-3">
              <div className="font-mono text-[11px] font-semibold tracking-[0.12em] text-amber-200 uppercase">No verified quote</div>
              <p className="mt-1 font-mono text-[9px] leading-relaxed text-muted">No provider-backed observation is currently available. Values will appear only after source and timestamp validation.</p>
            </div>
            <div className="font-mono text-[8px] tracking-[0.1em] text-muted/70 uppercase">Price, change, volume and OHLC values remain hidden until a provider observation is verified.</div>
          </>
        )}
      </div>
    </div>
  );
}

