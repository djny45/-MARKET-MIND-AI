"use client";

import { useMemo } from "react";
import { useMicrostructure, useQuotes } from "@/lib/api/hooks";
import type { NormalizedQuote } from "@/lib/api/types";

/** Real L2 DOM, liquidity heatmap, Time & Sales and venue map. Research only. */
export function LiveMicrostructure({ symbol = "BTCUSD" }: { symbol?: string }) {
  const feed = useMicrostructure(symbol);
  const quotes = useQuotes();
  const book = feed.data?.data;
  const state = feed.data?.state ?? "loading";
  const bids = book?.bids ?? [];
  const asks = book?.asks ?? [];
  const tape = book?.trades ?? [];
  const maxDepth = Math.max(1, ...bids.map((b) => b.total), ...asks.map((a) => a.total));
  const maxQty = Math.max(1, ...bids.map((b) => b.quantity), ...asks.map((a) => a.quantity));

  const venues = useMemo(() => {
    const rows = quotes.data?.data ?? [];
    const grouped = new Map<string, NormalizedQuote[]>();
    for (const quote of rows) {
      const key = quote.source ?? "unattributed";
      grouped.set(key, [...(grouped.get(key) ?? []), quote]);
    }
    return [...grouped.entries()].map(([source, items]) => ({
      source,
      count: items.length,
      live: items.filter((item) => item.status === "LIVE").length,
    })).sort((a, b) => b.count - a.count);
  }, [quotes.data]);

  return (
    <section className="inst-panel" aria-label={`Live microstructure ${symbol}`}>
      <div className="inst-head">
        <span className="inst-title mono">{symbol} · L2 BOOK / TAPE / VENUES</span>
        <span className="mono text-[8.5px] text-muted uppercase">
          {state} · {bids.length + asks.length} levels · {tape.length} trades
        </span>
      </div>
      <div className="inst-body" style={{ gap: 8 }}>
        {state === "loading" ? (
          <p className="m-0 font-mono text-[10px] text-muted">Loading verified order book and trades…</p>
        ) : state === "error" ? (
          <p className="m-0 font-mono text-[10px] text-rose">Book unavailable: {feed.data?.detail ?? "provider error"}</p>
        ) : state === "empty" || (bids.length === 0 && asks.length === 0 && tape.length === 0) ? (
          <p className="m-0 font-mono text-[10px] text-muted">No verified book or trade records for {symbol}.</p>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <div className="label mb-1">Bids</div>
                {bids.slice(0, 8).map((level) => (
                  <div key={`bid-${level.price}`} className="relative flex justify-between px-1 py-[1px] font-mono text-[9px] tabular-nums">
                    <span
                      aria-hidden="true"
                      className="absolute inset-y-0 right-0"
                      style={{ width: `${(level.total / maxDepth) * 100}%`, background: "rgba(8,153,129,0.13)" }}
                    />
                    <span className="relative text-mint">{level.price.toFixed(2)}</span>
                    <span className="relative text-muted">{level.quantity.toFixed(4)}</span>
                  </div>
                ))}
              </div>
              <div>
                <div className="label mb-1">Asks</div>
                {asks.slice(0, 8).map((level) => (
                  <div key={`ask-${level.price}`} className="relative flex justify-between px-1 py-[1px] font-mono text-[9px] tabular-nums">
                    <span
                      aria-hidden="true"
                      className="absolute inset-y-0 right-0"
                      style={{ width: `${(level.total / maxDepth) * 100}%`, background: "rgba(242,54,69,0.13)" }}
                    />
                    <span className="relative text-rose">{level.price.toFixed(2)}</span>
                    <span className="relative text-muted">{level.quantity.toFixed(4)}</span>
                  </div>
                ))}
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-y border-line/60 py-1 font-mono text-[9px] text-muted">
              <span>SPREAD <strong className="text-ink">{book?.spread ?? "—"}</strong></span>
              <span>MID <strong className="text-ink">{book?.mid ?? "—"}</strong></span>
              <span>SOURCE <strong className="text-ink">{book?.source}</strong></span>
            </div>
            <div>
              <div className="label mb-1">Time &amp; sales</div>
              <div className="tape-list" style={{ maxHeight: 140 }}>
                {tape.slice(0, 10).map((trade) => (
                  <div key={`trade-${trade.id}`} className="tape-row">
                    <span className="text-muted">{new Date(trade.time).toISOString().slice(11, 19)}</span>
                    <span className={trade.side === "buy" ? "text-mint" : "text-rose"}>{trade.side.toUpperCase()}</span>
                    <span className="text-right tabular-nums">{trade.price.toFixed(2)}</span>
                    <span className="text-right tabular-nums">{trade.quantity.toFixed(4)}</span>
                  </div>
                ))}
              </div>
            </div>
            <div>
              <div className="label mb-1">Venue map · verified quotes</div>
              {venues.length === 0 ? (
                <p className="m-0 font-mono text-[10px] text-muted">
                  {quotes.data?.state === "error" ? `Venue state error: ${quotes.data?.detail ?? "unknown"}` : "No venue observations published."}
                </p>
              ) : (
                <div className="flex flex-wrap gap-1">
                  {venues.map((venue) => (
                    <span key={venue.source} className="rounded-sm border border-line/70 bg-panel/70 px-2 py-1 font-mono text-[9px]">
                      <span className="text-ink">{venue.source}</span>
                      <span className="ml-2 text-muted">{venue.count} obs · {venue.live} live</span>
                    </span>
                  ))}
                </div>
              )}
            </div>
            <p className="m-0 font-mono text-[9px] leading-relaxed text-muted">
              Public L2 depth and trades; descriptive research only — no order routing, execution, or fabricated liquidity. Max level size {maxQty.toFixed(4)}.
            </p>
          </>
        )}
      </div>
    </section>
  );
}
