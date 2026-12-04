"use client";

import { useMemo, useState } from "react";
import { Chip, DirectionPill, Meter, PanelHeader } from "@/components/ui";
import { FOCUS_COLOR, formatUtcClock } from "@/lib/ui";
import { MARKETS, type MarketKey } from "@/lib/market";
import type { SignalView } from "@/lib/types";

export function SignalFeed({
  signals,
  onOpenAgent,
  onScan,
  scanning,
  autoScan,
  onToggleAutoScan,
  dataUnavailable = false,
}: {
  signals: SignalView[];
  onOpenAgent: (id: number) => void;
  onScan: () => void;
  scanning: boolean;
  autoScan: boolean;
  onToggleAutoScan: () => void;
  dataUnavailable?: boolean;
}) {
  const [filter, setFilter] = useState<"all" | MarketKey>("all");
  const visible = useMemo(
    () => (filter === "all" ? signals : signals.filter((signal) => signal.market === filter)),
    [filter, signals],
  );

  return (
    <div className="panel flex h-[540px] flex-col overflow-hidden rounded-xl">
      <PanelHeader
        title="Research Signals"
        subtitle="Provider-validated signals only"
        accent="#c4b5fd"
        right={
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={onToggleAutoScan}
              disabled={dataUnavailable}
              className="rounded-sm border px-1.5 py-[2px] font-mono text-[8.5px] tracking-[0.12em] uppercase transition-colors"
              style={{
                color: autoScan ? "#5fe6a6" : "#7c879e",
                borderColor: autoScan ? "rgba(87,224,160,0.45)" : "rgba(43,52,70,0.8)",
              }}
            >
              auto
            </button>
            <button
              type="button"
              onClick={onScan}
              disabled={scanning || dataUnavailable}
              className="rounded-sm border border-iris/40 bg-iris/10 px-1.5 py-[2px] font-mono text-[8.5px] tracking-[0.12em] text-iris uppercase transition-colors hover:bg-iris/20 disabled:opacity-50"
            >
              {scanning ? "…" : dataUnavailable ? "unavailable" : "scan"}
            </button>
          </div>
        }
      />
      <div className="flex flex-wrap gap-1 border-b border-line/60 px-3 py-1.5">
        {(["all", ...MARKETS.map((market) => market.key)] as const).map((key) => (
          <Chip
            key={key}
            active={filter === key}
            color={key === "all" ? "#c4b5fd" : FOCUS_COLOR[key]}
            onClick={() => setFilter(key)}
          >
            {key === "all" ? "all" : MARKETS.find((market) => market.key === key)?.short}
          </Chip>
        ))}
        <span className="ml-auto self-center font-mono text-[8px] tracking-[0.12em] text-muted/70 uppercase">
          utc timestamps
        </span>
      </div>

      <div className="flex-1 overflow-y-auto">
        {visible.length === 0 ? (
          <div className="p-6 text-center font-mono text-[10px] tracking-[0.12em] text-muted uppercase">
            verified research signals are currently unavailable
          </div>
        ) : null}
        {visible.map((signal) => {
          const accent = FOCUS_COLOR[signal.market] ?? "#a78bfa";
          return (
            <article
              key={signal.id}
              className="animate-rise border-b border-line/40 px-3 py-2.5 transition-colors hover:bg-white/[0.025]"
            >
              <div className="flex items-center gap-1.5">
                <DirectionPill direction={signal.direction} />
                <span className="font-mono text-[11px] font-medium text-ink">{signal.symbol}</span>
                <span className="rounded-[2px] border border-line/70 px-1 font-mono text-[8px] tracking-[0.1em] text-muted">
                  {signal.timeframe}
                </span>
                <span className="ml-auto font-mono text-[8.5px] tabular-nums text-muted/80">
                  {formatUtcClock(signal.createdAt)}
                </span>
              </div>

              <div className="mt-1.5 flex items-center gap-1.5">
                <span
                  className="font-mono text-[9.5px] tracking-[0.08em]"
                  style={{ color: accent }}
                  role="button"
                  tabIndex={0}
                  onClick={() => onOpenAgent(signal.agentId)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") onOpenAgent(signal.agentId);
                  }}
                >
                  {signal.codename}
                </span>
                <span className="truncate font-mono text-[8.5px] text-muted/80">{signal.role}</span>
                <span className="ml-auto shrink-0 font-mono text-[8.5px] text-muted">
                  acc <span className="text-ink/80">{signal.accuracy === null ? "—" : `${signal.accuracy.toFixed(1)}%`}</span>
                </span>
              </div>

              <p className="mt-1.5 line-clamp-2 text-[10.5px] leading-relaxed text-ink/60">{signal.rationale}</p>

              <div className="mt-1.5 flex items-center gap-2">
                <div className="flex-1">
                  <Meter value={signal.confidence} color={accent} />
                </div>
                <span className="font-mono text-[8.5px] tabular-nums text-muted">{signal.confidence}%</span>
                <span className="font-mono text-[8.5px] tabular-nums text-muted/80">
                  unverified signal levels are not displayed
                </span>
                <button
                  type="button"
                  onClick={() => onOpenAgent(signal.agentId)}
                  className="rounded-[2px] border border-line/70 px-1 py-[1px] font-mono text-[8px] tracking-[0.1em] text-muted uppercase transition-colors hover:border-iris/40 hover:text-iris"
                >
                  agent
                </button>
              </div>
            </article>
          );
        })}
      </div>

      <div className="flex items-center justify-between border-t border-line/70 bg-black/20 px-3 py-1.5">
        <span className="label">only provider-validated research signals are displayed</span>
        <span className="font-mono text-[8.5px] tracking-[0.12em] text-mint uppercase">
          {visible.filter((signal) => signal.direction === "bullish").length}L /{" "}
          {visible.filter((signal) => signal.direction === "bearish").length}S
        </span>
      </div>
    </div>
  );
}
