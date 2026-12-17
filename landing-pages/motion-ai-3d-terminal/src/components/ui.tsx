"use client";

import type { ReactNode } from "react";
import { FOCUS_COLOR, focusLabel } from "@/lib/ui";
import type { AgentStatus } from "@/lib/types";
import type { MarketKey } from "@/lib/market";

export function Delta({ value, decimals = 2, className = "" }: { value: number; decimals?: number; className?: string }) {
  const positive = value >= 0;
  return (
    <span
      className={`font-mono tabular-nums ${positive ? "text-mint" : "text-rose"} ${className}`}
    >
      {positive ? "▲" : "▼"} {Math.abs(value).toFixed(decimals)}%
    </span>
  );
}

export function FocusBadge({ focus, compact = false }: { focus: MarketKey | "macro"; compact?: boolean }) {
  const color = FOCUS_COLOR[focus] ?? "#7c879e";
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-sm border border-line/80 bg-white/[0.02] px-1.5 py-[2px] text-[10px] tracking-[0.06em] text-muted"
    >
      <span className="h-1 w-1 rounded-full" style={{ background: color }} />
      {compact ? focusLabel(focus) : focusLabel(focus)}
    </span>
  );
}

/** Single muted status-pill style: small dot + label, one shape/padding for
 *  every status. Only semantic up/down colors appear — no accent mixing. */
const STATUS_DOT: Record<AgentStatus, string> = {
  active: "#089981",
  debating: "#94a3b8",
  scanning: "#94a3b8",
  idle: "#94a3b8",
  "risk-hold": "#F23645",
  template: "#94a3b8",
};

export function StatusPill({ status }: { status: AgentStatus }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-sm border border-line/70 bg-white/[0.02] px-1.5 py-[2px] text-[10.5px] tracking-[0.04em] text-muted">
      <span
        className={`h-1.5 w-1.5 rounded-full ${status === "active" ? "animate-pulse-soft" : ""}`}
        style={{ background: STATUS_DOT[status] ?? "#94a3b8" }}
      />
      {status}
    </span>
  );
}

export function DirectionPill({ direction }: { direction: "bullish" | "bearish" | "neutral" }) {
  const map = {
    bullish: { color: "#089981", label: "LONG" },
    bearish: { color: "#F23645", label: "SHORT" },
    neutral: { color: "#94a3b8", label: "FLAT" },
  } as const;
  const style = map[direction];
  return (
    <span
      className="rounded-sm border px-1.5 py-[2px] font-mono text-[9.5px] font-semibold tracking-[0.14em]"
      style={{ color: style.color, borderColor: `${style.color}55`, background: `${style.color}12` }}
    >
      {style.label}
    </span>
  );
}

export function Meter({ value, color, height = 3 }: { value: number; color: string; height?: number }) {
  return (
    <div className="w-full overflow-hidden rounded-full bg-white/[0.06]" style={{ height }}>
      <div
        className="h-full rounded-full transition-all duration-500"
        style={{
          width: `${Math.max(2, Math.min(100, value))}%`,
          background: `linear-gradient(90deg, ${color}66, ${color})`,
          boxShadow: `0 0 8px ${color}66`,
        }}
      />
    </div>
  );
}

export function PanelHeader({
  title,
  subtitle,
  right,
  accent = "#f5a400",
}: {
  title: string;
  subtitle?: string;
  right?: ReactNode;
  accent?: string;
}) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-line/70 px-4 py-2.5">
      <div className="flex min-w-0 items-center gap-2">
        <span className="h-3 w-[2px] rounded-full" style={{ background: accent }} />
        <h2 className="truncate text-[12px] font-semibold text-ink/90">{title}</h2>
        {subtitle ? <span className="truncate text-[10.5px] text-muted">{subtitle}</span> : null}
      </div>
      {right}
    </div>
  );
}

export function Chip({
  active,
  children,
  onClick,
  color = "#f5a400",
}: {
  active?: boolean;
  children: ReactNode;
  onClick?: () => void;
  color?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="rounded-sm border px-2 py-[3px] font-mono text-[9.5px] tracking-[0.13em] uppercase transition-colors"
      style={{
        borderColor: active ? `${color}88` : "rgba(43,52,70,0.8)",
        color: active ? color : "#7c879e",
        background: active ? `${color}14` : "transparent",
      }}
    >
      {children}
    </button>
  );
}
