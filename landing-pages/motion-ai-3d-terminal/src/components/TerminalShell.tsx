"use client";

import { useCallback, useEffect, useState } from "react";
import { ReactiveCore } from "@/components/ReactiveCore";
import { MarketStrip, TickerTape } from "@/components/panels/MarketStrip";
import { type MarketKey } from "@/lib/market";
import type { MarketSnapshot } from "@/lib/types";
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
}: {
  initialSnapshot: MarketSnapshot;
}) {
  const [snapshot, setSnapshot] = useState<MarketSnapshot>(initialSnapshot);
  // Derived from the live payload so a refresh/recovery that changes the
  // database state also changes the banner and footer — never stale labels.
  const [selectedMarket, setSelectedMarket] = useState<MarketKey>("gold");
  const [now, setNow] = useState<Date | null>(null);
  const [connection, setConnection] = useState<"unavailable" | "stale">("unavailable");
  const [backend, setBackend] = useState<BackendSnapshot | null>(null);
  const [researchBars, setResearchBars] = useState<ResearchBarsResult | null>(null);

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

  const handleMarketChange = useCallback((market: MarketKey) => setSelectedMarket(market), []);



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
              <div className="hidden items-center rounded-sm border border-line/70 bg-panel/70 px-2 py-1 sm:flex">
                <span className="font-mono text-[9px] tracking-[0.12em] text-muted">AUTONOMOUS EXECUTION DISABLED</span>
              </div>
              <div className="hidden items-center gap-1.5 rounded-sm border border-line/70 bg-panel/70 px-2 py-1 md:flex">
                <span
                  className="h-1.5 w-1.5 rounded-full"
                  style={{
                    background: "#fd7f95",
                    boxShadow: "0 0 8px #fd7f95",
                  }}
                />
                <span className="font-mono text-[8.5px] tracking-[0.14em] text-muted uppercase">
                  market data unavailable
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

        <ReactiveCore
          instrument={undefined}
          stats={snapshot.agents}
          consensus={[]}
          signals={[]}
          selectedMarket={selectedMarket}
          onMarketChange={handleMarketChange}
        />

        
          <section className="panel rounded-xl border border-line/70 px-4 py-5">
          <div className="font-mono text-[9px] tracking-[0.16em] text-aqua uppercase">Agent activity disabled</div>
          <h2 className="mt-1 font-mono text-sm tracking-[0.12em] text-ink uppercase">Verified research workspace</h2>
          <p className="mt-2 max-w-3xl text-[11px] leading-relaxed text-muted">
            The 3D visualization and research tools remain available. Agent counts, consensus, P&amp;L, accuracy and generated signals are hidden until independently verifiable telemetry is connected. No simulated scan or order execution is running.
          </p>
        </section>

        <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-line/60 py-3 font-mono text-[8.5px] tracking-[0.12em] text-muted/70 uppercase">
          <span>market mind ai · verified provider observations only · no synthetic prices · research only</span>
          <span>3D visualization · autonomous scans disabled</span>
        </footer>
      </main>

    </div>
  );
}

