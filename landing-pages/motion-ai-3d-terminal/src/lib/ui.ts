import type { MarketKey } from "./market";

/**
 * Colour combination — "iris" theme.
 * Violet carries the product accent; each market desk keeps a distinct hue so
 * the single reactive scene can retint itself per desk.
 */
export const ACCENT = "#f5a400";
export const ACCENT_BRIGHT = "#ffc95e";
export const AQUA = "#ffb224";
export const MINT = "#4ade80";
export const ROSE = "#f87171";
export const AMBER = "#fbbf24";

export const FOCUS_COLOR: Record<string, string> = {
  gold: AMBER,
  silver: "#C7D0DB",
  crude: "#E07A5F",
  forex: AQUA,
  us: "#7fa6ff",
  india: MINT,
  crypto: "#F7931A",
  macro: "#d4d4d4",
};

export const STATUS_COLOR: Record<string, string> = {
  active: "#089981",
  scanning: "#94a3b8",
  debating: "#94a3b8",
  idle: "#94a3b8",
  "risk-hold": "#F23645",
};

export function focusLabel(focus: MarketKey | "macro"): string {
  if (focus === "gold") return "GOLD";
  if (focus === "silver") return "SILVER";
  if (focus === "crude") return "CRUDE";
  if (focus === "forex") return "FX";
  if (focus === "us") return "USA";
  if (focus === "india") return "INDIA";
  if (focus === "crypto") return "CRYPTO";
  return "MACRO";
}

export function formatUtcClock(iso: string): string {
  const date = new Date(iso);
  return `${date.getUTCHours().toString().padStart(2, "0")}:${date
    .getUTCMinutes()
    .toString()
    .padStart(2, "0")}:${date.getUTCSeconds().toString().padStart(2, "0")}`;
}

export function formatSignedPct(value: number, decimals = 2): string {
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(decimals)}%`;
}

export function formatMoney(value: number, decimals = 2): string {
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}`;
}
