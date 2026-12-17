"use client";

const MODULES = [
  { code: "01", name: "Footprint", detail: "Bid / ask volume clusters", requirement: "Trade prints + aggressor side" },
  { code: "02", name: "Delta / CVD", detail: "Aggressive volume imbalance", requirement: "Classified trade events" },
  { code: "03", name: "Volume Profile", detail: "POC · VAH · VAL", requirement: "Historical trade volume" },
  { code: "04", name: "TPO Profile", detail: "Time at price", requirement: "Timestamped trade history" },
  { code: "05", name: "DOM / Heatmap", detail: "Displayed liquidity by level", requirement: "Sequenced depth snapshots" },
  { code: "06", name: "Replay", detail: "Historical event reconstruction", requirement: "Persisted ordered events" },
] as const;

function StatusPill({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-sm border border-line/70 bg-white/[0.02] px-2 py-1 text-[10px] tracking-[0.04em] text-muted">
      <span className="h-1.5 w-1.5 rounded-full bg-muted/80" />
      {children}
    </span>
  );
}

export function OrderFlowLab() {
  return (
    <section
      aria-labelledby="order-flow-heading"
      className="panel panel-iris relative overflow-hidden rounded-xl"
      data-testid="order-flow-lab"
    >
      <div className="pointer-events-none absolute inset-0 opacity-30">
        <div className="grid-backdrop absolute inset-0" />
        <div className="absolute -right-16 -top-24 h-64 w-64 rounded-full bg-iris/10 blur-3xl" />
        <div className="absolute -bottom-24 left-1/3 h-48 w-48 rounded-full bg-white/[0.03] blur-3xl" />
      </div>

      <div className="relative border-b border-line/70 px-3 py-3 sm:px-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="h-3 w-[2px] rounded-full bg-iris" />
              <p className="text-[10.5px] tracking-[0.06em] text-muted uppercase">Market Mind · Research Module</p>
            </div>
            <h2 id="order-flow-heading" className="mt-1 text-base font-semibold text-ink sm:text-lg">
              Order Flow Lab
            </h2>
            <p className="mt-1 max-w-2xl text-[11px] leading-relaxed text-muted">
              Exocharts-inspired market microstructure research. Original analytics, public market-data feeds and transparent source attribution.
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            <StatusPill>Feed not connected</StatusPill>
            <span className="inline-flex items-center gap-1.5 rounded-sm border border-line/70 bg-white/[0.02] px-2 py-1 text-[10px] tracking-[0.04em] text-muted">
              <span className="h-1.5 w-1.5 rounded-full bg-iris/80" />
              Read-only
            </span>
          </div>
        </div>

        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
          {[
            ["TRADE EVENTS", "UNAVAILABLE"],
            ["AGGRESSOR SIDE", "UNAVAILABLE"],
            ["ORDER BOOK", "UNAVAILABLE"],
            ["HISTORICAL DEPTH", "UNAVAILABLE"],
          ].map(([label, value]) => (
            <div key={label} className="rounded-md border border-line/70 bg-void/55 px-2.5 py-2">
              <div className="font-mono text-[7px] tracking-[0.14em] text-muted/80 uppercase">{label}</div>
              <div className="mt-1 font-mono text-[9px] font-medium tracking-[0.1em] text-amber-200/90">{value}</div>
            </div>
          ))}
        </div>
      </div>

      <div className="relative grid gap-3 p-3 sm:p-4 lg:grid-cols-[1.05fr_1.4fr]">
        <div className="rounded-lg border border-line/70 bg-void/60 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-[8px] tracking-[0.16em] text-muted uppercase">Event pipeline</span>
            <span className="font-mono text-[8px] text-muted/70">01 / 04</span>
          </div>
          <div className="mt-3 space-y-2">
            {[
              ["PUBLIC TRADE STREAM", "Awaiting provider"],
              ["NORMALIZED EVENT STORE", "Not implemented"],
              ["ORDER-FLOW AGGREGATORS", "Not implemented"],
              ["RESEARCH VISUALIZATION", "Design stage"],
            ].map(([name, state], index) => (
              <div key={name} className="flex items-center gap-2">
                <span className={`grid h-6 w-6 shrink-0 place-items-center rounded border font-mono text-[8px] ${index === 0 ? "border-amber-300/30 text-amber-200" : "border-line text-muted"}`}>
                  0{index + 1}
                </span>
                <div className="min-w-0 flex-1 border-b border-line/50 pb-1.5">
                  <div className="font-mono text-[8px] tracking-[0.1em] text-ink/90">{name}</div>
                  <div className="mt-0.5 font-mono text-[8px] text-muted/75">{state}</div>
                </div>
                <span className="h-1.5 w-1.5 rounded-full bg-line-bright" />
              </div>
            ))}
          </div>
          <p className="mt-3 rounded-md border border-amber-300/15 bg-amber-300/[0.04] p-2 font-mono text-[8px] leading-relaxed text-amber-100/75">
            OHLCV candles and aggregated spot snapshots cannot reconstruct genuine historical footprint or DOM data.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {MODULES.map((module) => (
            <article key={module.code} className="group rounded-lg border border-line/70 bg-void/55 p-3 transition-colors hover:border-iris/35">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[8px] tracking-[0.16em] text-muted uppercase">{module.code} / ANALYTICS</span>
                <span className="rounded-sm border border-line px-1.5 py-0.5 font-mono text-[7px] tracking-[0.12em] text-muted uppercase">Planned</span>
              </div>
              <h3 className="mt-2 font-mono text-[11px] font-semibold tracking-[0.08em] text-ink">{module.name}</h3>
              <p className="mt-1 text-[10px] text-muted">{module.detail}</p>
              <p className="mt-2 border-t border-line/50 pt-2 font-mono text-[7.5px] leading-relaxed text-muted/75">
                NEEDS · {module.requirement}
              </p>
            </article>
          ))}
        </div>
      </div>

      <div className="relative flex flex-wrap items-center justify-between gap-2 border-t border-line/70 px-3 py-2.5 sm:px-4">
        <p className="font-mono text-[8px] tracking-[0.08em] text-muted/80">
          STATUS: DESIGN COMMITTED · ENGINE NOT IMPLEMENTED · NO LIVE ORDER-FLOW CLAIM
        </p>
        <p className="text-[8.5px] tracking-[0.12em] text-muted uppercase">Research only · No order execution</p>
      </div>
    </section>
  );
}
