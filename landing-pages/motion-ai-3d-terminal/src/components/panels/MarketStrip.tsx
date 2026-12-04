"use client";

import { FOCUS_COLOR } from "@/lib/ui";
import { MARKETS, type MarketKey } from "@/lib/market";
import type { MarketSnapshot } from "@/lib/types";

export function TickerTape() {
  return (
    <div className="ticker-mask relative overflow-hidden border-y border-line/70 bg-carbon/80">
      <div className="flex items-center justify-center gap-3 py-2 font-mono text-[9px] tracking-[0.14em] text-muted uppercase">
        **PROVIDER OBSERVATIONS ONLY · NO SYNTHETIC PRICES**
      </div>
    </div>
  );
}

type MarketStripProps = {
  sessions: MarketSnapshot["sessions"];
  selectedMarket: MarketKey;
  onMarketChange: (market: MarketKey) => void;
};

export function MarketStrip({ sessions, selectedMarket, onMarketChange }: MarketStripProps) {
  return (
    <div className="grid grid-cols-2 gap-2 xl:grid-cols-4">
      {MARKETS.map((market) => {
        const accent = FOCUS_COLOR[market.key];
        const session = sessions.find((item) => item.market === market.key);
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
              <span className="font-mono text-[9.5px] font-semibold tracking-[0.16em]" style={{ color: accent }}>
                {market.short}
              </span>
              <span className="font-mono text-[8px] tracking-[0.12em] text-muted uppercase">
                {session?.label ?? "—"}
              </span>
            </div>
            <div className="mt-2 font-mono text-[10px] tracking-[0.12em] text-muted uppercase">
              Price observations: use verified provider board
            </div>
          </button>
        );
      })}
    </div>
  );
}
