"use client";

import { useRef, useState } from "react";

/**
 * Docked research CLI (AETHER Sovereign Prime layout).
 * Read-only inspection commands against this app's own proxy routes:
 *   help | status | skills | bars [SYMBOL] [INTERVAL] | clear
 * No trading, order, or execution function exists here by design.
 */
type CliLine = { id: number; text: string; tone: "dim" | "ok" | "err" };

const HELP = [
  "AETHER research CLI — read-only commands:",
  "  status            terminal health + data origin",
  "  skills            skill catalog count + source",
  "  bars [SYMBOL] [INTERVAL]   latest direct-provider bar (default BTCUSD 4h)",
  "  clear             clear output",
  "No order execution, broker, or wallet functions exist in this terminal.",
];

async function fetchJson(path: string): Promise<Record<string, unknown> | null> {
  const response = await fetch(path, { cache: "no-store" });
  const payload = await response.json().catch(() => null);
  return payload && typeof payload === "object" ? (payload as Record<string, unknown>) : null;
}

export function PrimeCliDock() {
  const [lines, setLines] = useState<CliLine[]>([]);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const counter = useRef(0);

  const push = (text: string, tone: CliLine["tone"] = "dim") => {
    counter.current += 1;
    const id = counter.current;
    setLines((prev) => [...prev.slice(-60), { id, text, tone }]);
  };

  const run = async (raw: string) => {
    const trimmed = raw.trim();
    if (!trimmed || busy) return;
    push(`> ${trimmed}`);
    const [command, arg1 = "", arg2 = ""] = trimmed.split(/\s+/);
    setBusy(true);
    try {
      if (command === "help") {
        HELP.forEach((line) => push(line));
      } else if (command === "clear") {
        setLines([]);
      } else if (command === "status") {
        const health = await fetchJson("/api/health");
        if (!health) push("status: unavailable (no response)", "err");
        else push(`status: ok=${String(health.ok)} database=${String(health.database)} origin=${String(health.dataOrigin ?? "unknown")}`, "ok");
      } else if (command === "skills") {
        const catalog = await fetchJson("/api/skills");
        const count = typeof catalog?.count === "number" ? catalog.count : null;
        push(
          count !== null
            ? `skills: ${count} catalogued (source: ${String(catalog?.source ?? "backend")})`
            : "skills: unavailable",
          count !== null ? "ok" : "err",
        );
      } else if (command === "bars") {
        const symbol = /^[A-Z]{3,10}$/.test(arg1.toUpperCase()) ? arg1.toUpperCase() : "BTCUSD";
        const interval = ["15m", "1h", "4h", "1d"].includes(arg2) ? arg2 : "4h";
        const payload = await fetchJson(`/api/direct-bars?symbols=${encodeURIComponent(symbol)}&interval=${interval}`);
        const bars = Array.isArray(payload?.bars) ? payload.bars : [];
        const last = bars[bars.length - 1] as Record<string, unknown> | undefined;
        if (payload?.available === true && last) {
          push(
            `${symbol} ${interval} close=${String(last.close)} @ ${String(last.timestamp)} source=${String(last.source)}`,
            "ok",
          );
        } else {
          push(`bars: unavailable for ${symbol} ${interval} (${String(payload?.detail ?? "no data")})`, "err");
        }
      } else {
        push(`unknown command "${command}" — type help`, "err");
      }
    } catch {
      push(`command failed: ${command}`, "err");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-x-0 bottom-0 z-40 border-t border-line-bright bg-void/95 px-3 py-1.5 backdrop-blur" role="region" aria-label="Research CLI dock">
      {lines.length > 0 ? (
        <div className="mb-1 max-h-20 overflow-y-auto font-mono text-[10px] leading-relaxed" aria-live="polite">
          {lines.map((line) => (
            <div
              key={line.id}
              className={line.tone === "ok" ? "text-mint" : line.tone === "err" ? "text-rose" : "text-muted"}
            >
              {line.text}
            </div>
          ))}
        </div>
      ) : null}
      <form
        className="flex items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          setValue("");
          void run(value);
        }}
      >
        <span className="font-mono text-[10px] font-bold tracking-widest text-aqua" aria-hidden="true">AETHER&gt;</span>
        <input
          value={value}
          onChange={(event) => setValue(event.target.value)}
          placeholder={busy ? "running…" : "research CLI — type help (read-only, no order execution)"}
          disabled={busy}
          aria-label="Research CLI command"
          className="min-w-0 flex-1 bg-transparent font-mono text-[10.5px] text-ink outline-none placeholder:text-muted/60"
        />
        <span className="hidden font-mono text-[8px] tracking-[0.14em] text-muted/70 uppercase sm:inline">read-only</span>
      </form>
    </div>
  );
}
