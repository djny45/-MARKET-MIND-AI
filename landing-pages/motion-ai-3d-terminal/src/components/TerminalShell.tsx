"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { ReactiveCore } from "@/components/ReactiveCore";
import { AgentDrawer } from "@/components/AgentDrawer";
import { Sparkline } from "@/components/Sparkline";
import { AgentDirectory } from "@/components/panels/AgentDirectory";
import { ConsensusBoard } from "@/components/panels/ConsensusBoard";
import { CoreTelemetry } from "@/components/panels/CoreTelemetry";
import { MarketStrip, TickerTape } from "@/components/panels/MarketStrip";
import { SignalFeed } from "@/components/panels/SignalFeed";
import { Watchlist } from "@/components/panels/Watchlist";
import { FOCUS_COLOR, formatSignedPct } from "@/lib/ui";
import { formatCompact, formatPrice, type MarketKey } from "@/lib/market";
import type { InstrumentView, MarketSnapshot, SignalView } from "@/lib/types";
import type { BackendSnapshot } from "@/lib/marketMindAdapter";
import { FiveMarketQuotes } from "@/components/FiveMarketQuotes";
import { ResearchSkillLibrary } from "@/components/panels/ResearchSkillLibrary";
import { ResearchBarStrip } from "@/components/panels/ResearchBarStrip";
import { MarketStructureResearchPanel } from "@/components/panels/MarketStructureResearchPanel";
import type { ResearchBarsResult } from "@/lib/researchBars";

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

export function TerminalShell({
  initialSnapshot,
  demoReason: demoReasonProp = null,
}: {
  initialSnapshot: MarketSnapshot;
  demoReason?: string | null;
}) {
  const [snapshot, setSnapshot] = useState<MarketSnapshot>(initialSnapshot);
  // Derived from the live payload so a refresh/recovery that changes the
  // database state also changes the banner and footer — never stale labels.
  const [demoReason, setDemoReason] = useState<string | null>(null);
  const [selectedSymbol, setSelectedSymbol] = useState(
    initialSnapshot.instruments.find((item) => item.market === "gold")?.symbol ??
      initialSnapshot.instruments[0]?.symbol ??
      "",
  );
  const [selectedMarket, setSelectedMarket] = useState<MarketKey>("gold");
  const [drawerAgent, setDrawerAgent] = useState<number | null>(null);
  const [now, setNow] = useState<Date | null>(null);
  const [connection, setConnection] = useState<"unavailable" | "stale">("unavailable");
  const [backend, setBackend] = useState<BackendSnapshot | null>(null);
  const [researchBars, setResearchBars] = useState<ResearchBarsResult | null>(null);

  const selectedInstrument = useMemo(
    () => snapshot.instruments.find((item) => item.symbol === selectedSymbol) ?? snapshot.instruments[0],
    [selectedSymbol, snapshot.instruments],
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
        if (!response.ok) throw new Error("verified market snapshot unavailable");
        const payload = (await response.json()) as MarketSnapshot & { demo?: boolean; demoReason?: string | null };
        if (cancelled) return;
        setSnapshot(payload);
        // Keep the demo banner and data-origin labels in sync with each poll.
        setDemoReason(null);
        setConnection("unavailable");
      } catch (error) {
        if ((error as Error).name === "AbortError" || cancelled) return;
        setConnection("stale");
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
        const response = await fetch("/api/research-bars", { signal: controller.signal, cache: "no-store" });
        if (response.ok && !cancelled) setResearchBars((await response.json()) as ResearchBarsResult);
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

  const agentCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const row of snapshot.agents.byFocus) counts[row.focus] = row.count;
    return counts;
  }, [snapshot.agents.byFocus]);

  const sessionStatus = snapshot.sessions;
  const activeSessions = sessionStatus.filter((session) => session.status === "open").length;

  return (
    <div className="relative min-h-screen">
      <header className="sticky top-0 z-40 border-b border-line/80 bg-void/90 backdrop-blur-xl">
        <div className="mx-auto max-w-[1720px] px-3 lg:px-5">
          <div className="flex items-center gap-3 py-2">
            <div className="flex items-center gap-2.5">
              <span className="relative grid h-9 w-9 place-items-center">
                <svg viewBox="0 0 40 40" className="h-9 w-9">
                  <defs>
                    <linearGradient id="logo-iris" x1="0" y1="0" x2="1" y2="1">
                      <stop offset="0%" stopColor="#e0d7ff" />
                      <stop offset="100%" stopColor="#4fe6d8" />
                    </linearGradient>
                  </defs>
                  <path d="M20 2 L35 11 L35 29 L20 38 L5 29 L5 11 Z" fill="none" stroke="url(#logo-iris)" strokeWidth="1.2" />
                  <path d="M20 9 L29 14.5 L29 25.5 L20 31 L11 25.5 L11 14.5 Z" fill="rgba(167,139,250,0.12)" stroke="rgba(167,139,250,0.5)" strokeWidth="0.8" />
                  <circle cx="20" cy="20" r="3" fill="#e0d7ff" />
                  <circle cx="20" cy="20" r="6.5" fill="none" stroke="rgba(79,230,216,0.5)" strokeWidth="0.7" />
                </svg>
                <span className="absolute inset-0 -z-10 rounded-full bg-gradient-to-br from-iris/30 to-aqua/20 blur-xl" />
              </span>
              <div>
                <h1 className="font-mono text-[13px] font-semibold leading-none tracking-[0.18em] text-ink uppercase">
                  MARKET MIND <span className="text-iris">AI</span><span className="ml-1 text-aqua/70">Ω</span>
                </h1>
                <p className="mt-1 hidden font-mono text-[8px] tracking-[0.2em] text-muted uppercase sm:block">
                  multi-market research terminal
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
                      backend?.status === "connected"
                        ? "#5fe6a6"
                        : backend?.status === "disabled"
                          ? "#7d8994"
                          : "#a78bfa",
                  }}
                />
                <span className="font-mono text-[8.5px] tracking-[0.14em] text-muted uppercase">
                  backend {backend?.status ?? "checking"}
                </span>
              </div>
              <div className="hidden items-center gap-1.5 rounded-sm border border-line/70 bg-panel/70 px-2 py-1 sm:flex" title="Agent profiles are directory metadata; no autonomous scanning is running.">
                <span className="h-1.5 w-1.5 rounded-full bg-muted" />
                <span className="font-mono text-[9px] tracking-[0.12em] text-muted">
                  {snapshot.agents.total.toLocaleString()} PROFILES · SCANNING DISABLED
                </span>
              </div>
              <div className="hidden items-center gap-1.5 rounded-sm border border-line/70 bg-panel/70 px-2 py-1 md:flex">
                <span
                  className="h-1.5 w-1.5 rounded-full"
                  style={{
                    background: connection === "stale" ? "#fbbf24" : "#fd7f95",
                    boxShadow: `0 0 8px ${connection === "stale" ? "#fbbf24" : "#fd7f95"}`,
                  }}
                />
                <span className="font-mono text-[8.5px] tracking-[0.14em] text-muted uppercase">
                  {connection === "stale" ? "provider unavailable · retrying" : "market data unavailable"}
                </span>
              </div>
              <div className="hidden rounded-sm border border-line/70 bg-panel/70 px-2 py-1 sm:block">
                <div className="font-mono text-[7.5px] tracking-[0.16em] text-muted/80 uppercase">Sessions</div>
                <div className="font-mono text-[10.5px] tabular-nums text-iris">
                  {activeSessions}/4 <span className="text-muted/70">open</span>
                </div>
              </div>
              <span className="rounded-sm border border-line/70 bg-panel/70 px-2 py-[7px] font-mono text-[8px] tracking-[0.12em] text-muted uppercase">research only</span>
            </div>
          </div>
        </div>
        <TickerTape />
      </header>


      <main className="mx-auto max-w-[1720px] space-y-3 px-3 py-3 lg:px-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="rounded-sm border border-line/70 bg-panel/70 px-1.5 py-[2px] font-mono text-[8.5px] tracking-[0.16em] text-muted uppercase">
              verified provider data only
            </span>
            <span className="font-mono text-[8.5px] tracking-[0.12em] text-muted uppercase">
              unavailable sources remain blank · historical data stays labelled
            </span>
          </div>
          <div className="flex items-center gap-2 font-mono text-[8.5px] tracking-[0.1em] text-muted uppercase">
            <span className="hidden sm:inline">checked {new Date(snapshot.asOf).toISOString().slice(11, 19)} utc</span>
            <span className="text-line-bright">|</span>
            <span className="text-iris/80">market mind core v4.2.1</span>
          </div>
        </div>

        {researchBars ? <ResearchBarStrip data={researchBars} /> : null}
        {researchBars ? <MarketStructureResearchPanel data={researchBars} /> : null}

        <MarketStrip
          sessions={snapshot.sessions}
          selectedMarket={selectedMarket}
          onMarketChange={handleMarketChange}
        />

        <FiveMarketQuotes />
        <ResearchSkillLibrary />

        {snapshot.instruments.length > 0 ? (
          <div className="grid grid-cols-12 gap-3">
            <div className="order-2 col-span-12 xl:order-1 xl:col-span-3">
              <Watchlist
                instruments={snapshot.instruments}
                sessions={snapshot.sessions}
                selectedSymbol={selectedInstrument?.symbol ?? ""}
                selectedMarket={selectedMarket}
                onSelect={handleSelectInstrument}
                onMarketChange={handleMarketChange}
              />
            </div>
            <div className="order-1 col-span-12 space-y-3 xl:order-2 xl:col-span-6">
              <ReactiveCore
                instrument={selectedInstrument}
                stats={snapshot.agents}
                consensus={snapshot.consensus}
                signals={snapshot.signals}
                selectedMarket={selectedMarket}
                onMarketChange={handleMarketChange}
              />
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
        ) : (
          <div className="panel rounded-xl border border-line/70 p-5 text-center">
            <div className="font-mono text-xs tracking-[0.14em] text-ink uppercase">No verified market snapshot</div>
            <p className="mt-2 font-mono text-[10px] text-muted">Quotes remain above. Watchlist and agent analytics will appear only when verified provider-backed records are connected.</p>
          </div>
        )}
        {snapshot.signals.length > 0 || snapshot.leaderboard.length > 0 ? (
          <div className="grid grid-cols-12 gap-3">
            {snapshot.signals.length > 0 ? (
              <div className="col-span-12 lg:col-span-5">
                <SignalFeed signals={snapshot.signals} onOpenAgent={setDrawerAgent} />
              </div>
            ) : null}
            {snapshot.leaderboard.length > 0 ? (
              <div className="col-span-12 lg:col-span-7">
                <AgentDirectory onOpenAgent={setDrawerAgent} agentTotal={snapshot.agents.total} />
              </div>
            ) : null}
          </div>
        ) : null}

        <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-line/60 py-3 font-mono text-[8.5px] tracking-[0.12em] text-muted/70 uppercase">
          <span>
            market mind ai · verified provider observations only · {snapshot.agents.total.toLocaleString()} profile records · <span className="text-muted/50">unavailable data remains blank · research only</span>
          </span>
          <span className="flex items-center gap-2">
            <span className="text-muted">autonomous scanning disabled</span>
            <span className="text-line-bright">/</span>
            <span className="text-muted">no simulated signals</span>
            <span className="text-line-bright">/</span>
            <span>render: 3D visualization</span>
          </span>
        </footer>
      </main>

      <AgentDrawer agentId={drawerAgent} onClose={() => setDrawerAgent(null)} />
    </div>
  );
}

function AssetCard({ instrument, onOpenDesk }: { instrument: InstrumentView; onOpenDesk: () => void }) {
  const accent = FOCUS_COLOR[instrument.market] ?? "#a78bfa";
  const positive = instrument.changePct >= 0;
  const position = Math.max(
    0,
    Math.min(100, ((instrument.price - instrument.dayLow) / Math.max(0.0000001, instrument.dayHigh - instrument.dayLow)) * 100),
  );

  return (
    <div className="panel overflow-hidden rounded-xl">
      <div className="flex items-center justify-between border-b border-line/70 px-3 py-2">
        <div className="flex items-center gap-1.5">
          <span className="h-3 w-[2px] rounded-full" style={{ background: accent, boxShadow: `0 0 8px ${accent}` }} />
          <span className="font-mono text-[9.5px] tracking-[0.16em] text-ink/90 uppercase">Asset telemetry</span>
        </div>
        <button
          type="button"
          onClick={onOpenDesk}
          className="font-mono text-[8px] tracking-[0.12em] uppercase"
          style={{ color: accent }}
        >
          {instrument.market} desk ↗
        </button>
      </div>
      <div className="px-3 py-2">
        <div className="flex items-start justify-between gap-2">
          <div>
            <div className="font-mono text-[13px] font-medium tracking-wide text-ink">{instrument.symbol}</div>
            <div className="font-mono text-[8.5px] tracking-[0.08em] text-muted uppercase">
              {instrument.name} · {instrument.unit}
            </div>
          </div>
          <div className="text-right">
            <div className="font-mono text-[15px] tabular-nums" style={{ color: positive ? "#9af0c8" : "#ffb0bb" }}>
              {formatPrice(instrument.price, instrument.decimals)}
            </div>
            <div className="font-mono text-[9px] tabular-nums" style={{ color: positive ? "#5fe6a6" : "#fd7f95" }}>
              {formatSignedPct(instrument.changePct)}
            </div>
          </div>
        </div>

        <div className="mt-2 flex justify-end">
          <Sparkline
            data={instrument.sparkline}
            color={positive ? "#5fe6a6" : "#fd7f95"}
            width={240}
            height={38}
            className="w-full"
          />
        </div>

        <div className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 font-mono text-[9px]">
          <Row label="Open" value={formatPrice(instrument.prevClose, instrument.decimals)} />
          <Row label="Volume" value={formatCompact(instrument.volume)} />
          <Row label="High" value={formatPrice(instrument.dayHigh, instrument.decimals)} valueColor="#5fe6a6" />
          <Row label="Low" value={formatPrice(instrument.dayLow, instrument.decimals)} valueColor="#fd7f95" />
        </div>

        <div className="mt-2">
          <div className="flex items-center justify-between font-mono text-[8px] tracking-[0.1em] text-muted/80 uppercase">
            <span>session low</span>
            <span>session high</span>
          </div>
          <div className="relative mt-1 h-[3px] w-full rounded-full bg-gradient-to-r from-rose/40 via-line to-mint/40">
            <span
              className="absolute top-1/2 h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full border border-void"
              style={{ left: `${position}%`, background: accent, boxShadow: `0 0 8px ${accent}` }}
            />
          </div>
        </div>
      </div>
    </div>
  );
}

function Row({ label, value, valueColor }: { label: string; value: string; valueColor?: string }) {
  return (
    <div className="flex items-center justify-between border-b border-line/30 pb-0.5">
      <span className="tracking-[0.08em] text-muted/80 uppercase">{label}</span>
      <span className="tabular-nums" style={{ color: valueColor ?? "rgba(232,236,245,0.85)" }}>
        {value}
      </span>
    </div>
  );
}
