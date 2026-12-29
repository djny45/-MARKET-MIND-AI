"use client";

import { useCallback, useEffect, useState } from "react";
import { hasValidProvenance, normalizeFiveMarketPayload } from "@/lib/quoteState";

type Quote = {
  symbol: string;
  name: string;
  currency: string;
  price_unit?: string | null;
  benchmark?: string | null;
  last?: number | null;
  price?: number | null;
  bid?: number | null;
  ask?: number | null;
  change_pct: number | null;
  timestamp?: string | null;
  event_at?: string | null;
  retrieved_at?: string | null;
  status: string;
  status_label?: string;
  source?: string | null;
  metadata?: { price_unit?: string | null; benchmark?: string | null };
  reason?: string | null;
  stale?: boolean;
};

type Market = {
  market_group: string;
  market_status: string;
  headline: string;
  adapter?: { name?: string; limitations?: string[] };
  quotes: Quote[];
};

type Snapshot = {
  generated_at?: string;
  markets: Market[];
  totals?: { markets: number; quotes: number; usable: number; unavailable: number; stale: number };
};

const MARKET_LABELS: Record<string, string> = {
  us: "US MARKETS",
  india: "INDIA · NSE / BSE",
  forex: "FOREX",
  crypto: "CRYPTO",
  commodities: "COMMODITIES",
};

function formatPrice(quote: Quote): string {
  if (!hasValidProvenance(quote as any) || quote.stale) return "—";
  if (quote.last == null || !Number.isFinite(quote.last) || quote.last <= 0) return "—";
  const value = `${quote.last.toLocaleString("en-US", { maximumFractionDigits: 6 })} ${quote.currency}`;
  return quote.source === "siftingio-commodities" && quote.bid != null && quote.ask != null
    ? `MIDPOINT · ${value}`
    : value;
}

function formatTime(value?: string | null): string {
  if (!value) return "no provider observation";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "time unavailable" : date.toLocaleString();
}

function statusTone(status: string): string {
  switch (status.toUpperCase()) {
    case "LIVE": return "text-emerald-300 border-emerald-400/30 bg-emerald-400/10";
    case "DELAYED": return "text-amber-200 border-amber-400/30 bg-amber-400/10";
    case "HISTORICAL": return "text-sky-200 border-sky-400/30 bg-sky-400/10";
    case "SYNTHETIC": return "text-violet-200 border-violet-400/30 bg-violet-400/10";
    case "UNAVAILABLE": return "text-muted border-line/60 bg-white/[0.03]";
    default: return "text-rose-200 border-rose-400/30 bg-rose-400/10";
  }
}

export function FiveMarketQuotes({ externalSnapshot, externalFailed = false }: { externalSnapshot?: Snapshot | null; externalFailed?: boolean } = {}) {
  const [ownSnapshot, setOwnSnapshot] = useState<Snapshot | null>(null);
  const snapshot = externalSnapshot !== undefined ? externalSnapshot : ownSnapshot;
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [checkedAt, setCheckedAt] = useState<string | null>(null);

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const response = await fetch("/api/five-market", {
        cache: "no-store",
        signal,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(
          typeof payload?.detail === "string" ? payload.detail : `Research API unavailable (${response.status})`,
        );
      }
      if (!payload || !Array.isArray(payload.markets)) {
        throw new Error("Research API returned an invalid market snapshot");
      }
      const normalized = normalizeFiveMarketPayload(payload);
      setOwnSnapshot(normalized as unknown as Snapshot);
      setError(null);
      setCheckedAt(new Date().toISOString());
      setLoading(false);
    } catch (cause) {
      if (cause instanceof Error && cause.name === "AbortError") return;
      setOwnSnapshot(null);
      setError(cause instanceof Error ? cause.message : "Research API unavailable");
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (externalSnapshot !== undefined) return; // shell owns fetching/polling
    const controller = new AbortController();
    const initialRequest = Promise.resolve().then(() => load(controller.signal));
    const timer = setInterval(() => void load(), 60_000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [load, externalSnapshot]);

  const effectiveLoading = externalSnapshot !== undefined ? snapshot === null && !externalFailed : loading;
  const effectiveError = externalSnapshot !== undefined ? (externalFailed ? "Research API unavailable" : null) : error;
  const markets = [...(snapshot?.markets ?? [])].sort((a, b) => {
    const order = ["us", "india", "forex", "crypto", "commodities"];
    return order.indexOf(a.market_group) - order.indexOf(b.market_group);
  });

  return (
    <section className="panel space-y-3 rounded-xl border border-aqua/20 p-3 sm:p-4" aria-label="Verified five-market research prices">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="font-mono text-[9px] tracking-[0.18em] text-aqua uppercase">Market data connection status</div>
          <h2 className="mt-1 font-mono text-sm tracking-[0.12em] text-ink uppercase">Five-market data board</h2>
          <p className="mt-1 text-[10px] text-muted">Read-only provider status · source timestamps when available · no order execution</p>
        </div>
        <div className="text-right font-mono text-[9px] text-muted">
          <div>{effectiveLoading ? "CONNECTING…" : effectiveError ? "SOURCE UNAVAILABLE" : "API CONNECTED"}</div>
          <div className="mt-1">Checked {snapshot?.generated_at ? formatTime(snapshot.generated_at) : checkedAt ? formatTime(checkedAt) : "—"}</div>
        </div>
      </div>

      {effectiveError ? (
        <div role="status" className="rounded-md border border-rose-400/30 bg-rose-400/5 p-3 font-mono text-[10px] text-rose-200">
          Verified quote provider unavailable: {effectiveError}. No market price is being substituted.
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-1.5 font-mono text-[8px] text-muted" aria-label="Quote status legend">
        <span className="uppercase tracking-[0.12em]">Status legend:</span>
        <span className="rounded border border-emerald-400/30 bg-emerald-400/10 px-1 py-0.5 text-emerald-300">LIVE · attested</span>
        <span className="rounded border border-amber-400/30 bg-amber-400/10 px-1 py-0.5 text-amber-200">DELAYED</span>
        <span className="rounded border border-sky-400/30 bg-sky-400/10 px-1 py-0.5 text-sky-200">HISTORICAL</span>
        <span className="rounded border border-line/60 bg-white/[0.03] px-1 py-0.5 text-muted">UNAVAILABLE · fail-closed</span>
      </div>

      {snapshot?.totals ? (
        <div className="flex flex-wrap gap-x-4 gap-y-1 border-y border-line/50 py-2 font-mono text-[9px] text-muted">
          <span>{snapshot.totals.markets} markets</span>
          <span>{snapshot.totals.usable} usable quotes</span>
          <span>{snapshot.totals.unavailable} unavailable</span>
          <span>{snapshot.totals.stale} stale</span>
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-5">
        {markets.map((market) => (
          <article key={market.market_group} className="min-w-0 rounded-lg border border-line/60 bg-carbon/40 p-2.5">
            <div className="mb-2 flex items-center justify-between gap-2">
              <h3 className="font-mono text-[9px] tracking-[0.13em] text-ink uppercase">
                {MARKET_LABELS[market.market_group] ?? market.market_group}
              </h3>
              <span className="font-mono text-[8px] text-muted">{market.market_status}</span>
            </div>
            <p className="mb-2 min-h-7 text-[9px] leading-relaxed text-muted">{market.headline}</p>
            <div className="space-y-2">
              {market.quotes.map((quote) => (
                <div key={quote.symbol} className="border-t border-line/40 pt-2">
                  <div className="flex items-start justify-between gap-1">
                    <div className="min-w-0">
                      <div className="truncate font-mono text-[10px] text-ink">{quote.symbol}</div>
                      <div className="truncate text-[9px] text-muted">{quote.name}</div>
                    </div>
                    <span className={`shrink-0 rounded border px-1 py-0.5 font-mono text-[7px] ${statusTone(quote.status_label ?? quote.status)}`}>
                      {quote.status_label ?? quote.status}
                    </span>
                  </div>
                  <div className="mt-1 font-mono text-[13px] tabular-nums text-ink">{formatPrice(quote)}</div>
                  <div className="mt-1 text-[8px] leading-relaxed text-muted">
                    {quote.price_unit ?? quote.benchmark ?? ""}
                  </div>
                  <div className="mt-1 break-all text-[8px] text-muted">Source: {quote.source ?? "no provider connected"}</div>
                  <div className="mt-0.5 text-[8px] text-muted">Event time: {formatTime(quote.timestamp)}</div>
                  <div className="mt-0.5 text-[8px] text-muted">Retrieved: {formatTime(quote.retrieved_at)}</div>
                  {quote.stale ? <div className="mt-1 font-mono text-[8px] text-amber-200">STALE OBSERVATION</div> : null}
                  {quote.reason ? <div className="mt-1 text-[8px] leading-relaxed text-rose-200">{quote.reason}</div> : null}
                  {quote.last != null && Number.isFinite(quote.last) && quote.last > 0 && !hasValidProvenance(quote as any) ? (
                    <div className="mt-1 text-[8px] text-muted">Price withheld: source or timestamp validation failed.</div>
                  ) : null}
                </div>
              ))}
            </div>
            {market.adapter?.limitations?.length ? (
              <p className="mt-2 border-t border-line/40 pt-2 text-[8px] leading-relaxed text-muted">
                {market.adapter.limitations[0]}
              </p>
            ) : null}
          </article>
        ))}
      </div>
      <div className="text-[8px] leading-relaxed text-muted">
        A price is displayed only when its source, event time, retrieval time and status pass validation. MCX contract prices require verified contract mappings.
      </div>
    </section>
  );
}
