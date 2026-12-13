"use client";

import { FOCUS_COLOR } from "@/lib/ui";
import { MARKETS, type MarketKey } from "@/lib/market";
import type { ConsensusView, InstrumentView, MarketSnapshot } from "@/lib/types";

export function TickerTape({ instruments }: { instruments: InstrumentView[] }) {
  const items = [...instruments, ...instruments];
  return (
    <div className="ticker-mask relative overflow-hidden border-y border-line/70 bg-carbon/80">
      <div className="pointer-events-none absolute inset-y-0 left-0 z-10 w-16 bg-gradient-to-r from-void to-transparent" />
      <div className="pointer-events-none absolute inset-y-0 right-0 z-10 w-16 bg-gradient-to-l from-void to-transparent" />
      <div className="ticker-track items-center gap-6 py-1.5">
        {items.map((instrument, index) => (
          <div key={`${instrument.id}-${index}`} className="flex shrink-0 items-center gap-2 whitespace-nowrap">
            <span className="font-mono text-[10px] tracking-[0.1em] text-iris/90">{instrument.symbol}</span>
            {instrument.price > 0 ? (
              <span className="font-mono text-[9px] tracking-[0.1em] text-muted uppercase">{instrument.price.toLocaleString("en-US", { maximumFractionDigits: 6 })} {instrument.currency} · {instrument.kind}</span>
            ) : (
              <span className="font-mono text-[9px] tracking-[0.1em] text-muted uppercase">NO VERIFIED QUOTE</span>
            )}
            <span className="text-[8px] text-line-bright">◆</span>
          </div>
        ))}
      </div>
    </div>
  );
}

type MarketStripProps = {
  sessions: MarketSnapshot["sessions"];
  instruments: InstrumentView[];
  consensus: ConsensusView[];
  selectedMarket: MarketKey;
  onMarketChange: (market: MarketKey) => void;
};

export function MarketStrip({
  sessions,
  instruments,
  consensus,
  selectedMarket,
  onMarketChange,
}: MarketStripProps) {
  return (
    <div className="grid grid-cols-2 gap-2 xl:grid-cols-4">
      {MARKETS.map((market) => {
        const accent = FOCUS_COLOR[market.key];
        const session = sessions.find((item) => item.market === market.key);
        const own = instruments.filter((item) => item.market === market.key);
        
        const view = consensus.find((item) => item.market === market.key);
        const selected = selectedMarket === market.key;

        return (
          <button
            key={market.key}
            type="button"
            onClick={() => onMarketChange(market.key)}
            className="panel group relative overflow-hidden rounded-lg px-3 py-2 text-left transition-all hover:border-line-bright"
            style={{ borderColor: selected ? `${accent}66` : undefined, boxShadow: selected ? `0 0 24px -12px ${accent}` : undefined }}
          >
            <span className="absolute inset-x-0 top-0 h-px" style={{ background: `linear-gradient(90deg, transparent, ${accent}aa, transparent)` }} />
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <span className="font-mono text-[9.5px] font-semibold tracking-[0.16em]" style={{ color: accent }}>
                  {market.short}
                </span>
                <span className="truncate font-mono text-[8px] tracking-[0.1em] text-muted/80 uppercase">{market.label}</span>
              </div>
              <span
                className="flex items-center gap-1 rounded-sm px-1 py-[1px] font-mono text-[8px] tracking-[0.12em] uppercase"
                style={{
                  color: session?.status === "open" ? "#4ade80" : "#ffa8b6",
                  background: session?.status === "open" ? "rgba(87,224,160,0.1)" : "rgba(255,125,136,0.08)",
                }}
              >
                <span
                  className="h-1 w-1 rounded-full"
                  style={{ background: session?.status === "open" ? "#4ade80" : "#f87171" }}
                />
                {session?.label ?? "—"}
              </span>
            </div>
            <div className="mt-1.5 grid grid-cols-1 gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
              <div className="min-w-0">
                {own.find((item) => item.price > 0) ? (
                  <>
                    <div className="break-words font-mono text-[10px] font-semibold tracking-[0.08em] text-ink uppercase sm:text-[11px]">
                      {own.find((item) => item.price > 0)!.symbol} · {own.find((item) => item.price > 0)!.price.toLocaleString("en-US", { maximumFractionDigits: 6 })} {own.find((item) => item.price > 0)!.currency}
                    </div>
                    <div className="font-mono text-[8px] tracking-[0.1em] text-muted/80 uppercase">
                      {own.find((item) => item.price > 0)!.kind} · verified provider quote
                    </div>
                  </>
                ) : (
                  <>
                    <div className="break-words font-mono text-[10px] font-semibold tracking-[0.08em] text-muted uppercase sm:text-[11px]">
                      NO VERIFIED QUOTE
                    </div>
                    <div className="font-mono text-[8px] tracking-[0.1em] text-muted/80 uppercase">
                      {own.length} instrument definitions · provider values pending
                    </div>
                  </>
                )}
              </div>
              <div className="text-right">
                <div className="font-mono text-[8px] tracking-[0.12em] text-muted/80 uppercase">consensus unavailable</div>
                <div
                  className="font-mono text-[10px] tracking-[0.1em] uppercase"
                  style={{ color: view?.bias === "long" ? "#4ade80" : view?.bias === "short" ? "#f87171" : "#f5a400" }}
                >
                  {view && view.count > 0 ? view.bias : "unavailable"}
                </div>
              </div>
            </div>
            <div className="mt-1.5 border-t border-line/40 pt-1 font-mono text-[7px] tracking-[0.1em] text-muted/80 uppercase">
              {own.some((item) => item.price > 0) ? "Verified provider quote shown · not a measured metric" : "Quote coverage unavailable · not a measured metric"}
            </div>
          </button>
        );
      })}
    </div>
  );
}
