"use client";

/**
 * Data sources — keyless endpoint registry with server-side health probe.
 *
 * Probing happens on the server because these hosts don't reliably send CORS
 * headers; the browser only calls /api/sources/probe. Key-required providers
 * are listed, not probed. This panel reports reachability only — it never
 * places orders or executes anything.
 */
import { useCallback, useEffect, useState } from "react";
import type { SourceStatus } from "@/lib/dataSources";
import type { KeylessReadings } from "@/lib/keyless";

function stateStyle(state: SourceStatus["state"], ok?: boolean): string {
  if (state === "key_required") return "#f5a400";
  if (state === "skipped") return "#5a677d";
  return ok ? "#089981" : "#F23645";
}

export function DataSources() {
  const [statuses, setStatuses] = useState<SourceStatus[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [readings, setReadings] = useState<KeylessReadings | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/keyless", { cache: "no-store" })
      .then((response) => response.json().catch(() => null))
      .then((payload) => {
        if (!cancelled && payload && payload.generatedAt) {
          setReadings(payload as KeylessReadings);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const probe = useCallback(() => {
    setLoading(true);
    fetch("/api/sources/probe", { cache: "no-store" })
      .then((response) => response.json().catch(() => null))
      .then((payload) => {
        if (payload && Array.isArray(payload.sources)) setStatuses(payload.sources as SourceStatus[]);
      })
      .catch(() => undefined)
      .finally(() => setLoading(false));
  }, []);

  return (
    <section className="inst-panel" aria-label="Data sources" data-testid="data-sources">
      <div className="inst-head">
        <span className="inst-title mono">Data Sources</span>
        <button type="button" className="mono text-[8.5px] text-aqua hover:underline" onClick={probe} disabled={loading}>
          {loading ? "PROBING…" : "PROBE"}
        </button>
      </div>
      <div className="inst-body">
        {statuses === null ? (
          <p className="m-0 font-mono text-[10px] text-muted">Press PROBE to test keyless reachability (server-side, 6s timeout each).</p>
        ) : (
          <table className="w-full border-collapse font-mono text-[9px] tabular-nums">
            <thead>
              <tr className="border-b border-line/60 text-left text-muted uppercase">
                <th className="py-1 pr-2 font-normal">source</th>
                <th className="py-1 pr-2 font-normal">kind</th>
                <th className="py-1 pr-2 font-normal">key</th>
                <th className="py-1 font-normal">status</th>
              </tr>
            </thead>
            <tbody>
              {statuses.map((source) => (
                <tr key={source.id} className="border-b border-line/30">
                  <td className="py-1 pr-2">
                    {source.name}
                    <span className="block text-[8px] text-muted/80">{source.feeds}</span>
                  </td>
                  <td className="py-1 pr-2 text-muted">{source.kind}</td>
                  <td className="py-1 pr-2 text-muted">{source.requiresKey ? "required" : "keyless"}</td>
                  <td className="py-1" style={{ color: stateStyle(source.state, source.ok) }}>
                    {source.state === "key_required" ? "NEEDS KEY" : source.state === "skipped" ? "SKIPPED" : source.ok ? "OK" : "FAIL"}
                    <span className="block text-[8px] text-muted/80">{source.detail ?? ""}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="mt-2 mb-1 font-mono text-[8.5px] uppercase tracking-[0.1em] text-muted">Keyless readings (server-side)</p>
        {readings ? (
          <div className="font-mono text-[9px] tabular-nums">
            <div>USDINR {readings.usdinr === null ? "—" : readings.usdinr.toFixed(2)}</div>
            <div>BTC INR {readings.btcInr === null ? "—" : `₹${readings.btcInr.toLocaleString()}`}</div>
            <div>ETH INR {readings.ethInr === null ? "—" : `₹${readings.ethInr.toLocaleString()}`}</div>
            <div>
              BTC 1m {readings.btc1m ? `close ${readings.btc1m.close.toFixed(2)} @ ${readings.btc1m.time.slice(11, 19)}Z` : "—"}
            </div>
            {readings.extras.map((extra) => (
              <div key={extra.id}>
                {extra.label} {extra.value === null ? "—" : extra.value}
                {extra.detail ? <span className="text-muted"> · {extra.detail}</span> : null}
              </div>
            ))}
            {readings.errors.length > 0 ? (
              <div className="mt-1 text-[8px] text-muted/80">{readings.errors.join(" · ")}</div>
            ) : null}
          </div>
        ) : (
          <p className="m-0 font-mono text-[9px] text-muted">Loading keyless readings…</p>
        )}
        <p className="mt-2 mb-0 font-mono text-[8.5px] uppercase tracking-[0.1em] text-muted">
          reachability only · no keys stored · no execution endpoint
        </p>
      </div>
    </section>
  );
}
