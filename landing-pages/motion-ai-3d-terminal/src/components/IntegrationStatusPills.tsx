"use client";

import type { IntegrationKeyStatus } from "@/lib/marketMindAdapter";

/**
 * Masked credential presence for optional external research integrations.
 * A green dot means only "a backend env var is non-empty" — never a verified
 * connection, a live price, an entitlement or a trading capability. No secret
 * value ever reaches this component.
 */
export function IntegrationStatusPills({
  integrations,
}: {
  integrations?: IntegrationKeyStatus[];
}) {
  if (!integrations?.length) return null;
  return (
    <div
      className="hidden items-center gap-2 rounded-sm border border-line/70 bg-panel/70 px-2 py-1 xl:flex"
      title="Backend credential presence only. No secret value, live price or trading capability is shown."
    >
      <span className="font-mono text-[8px] tracking-[0.14em] text-muted uppercase">keys</span>
      {integrations.map((item) => (
        <span
          key={item.name}
          className="flex items-center gap-1"
          title={`${item.label}: ${item.credential_configured ? "credential configured" : "not configured"}. ${item.boundary}`}
        >
          <span
            className="h-1.5 w-1.5 rounded-full"
            style={{ background: item.credential_configured ? "#5fe6a6" : "#7d8994" }}
          />
          <span className="font-mono text-[8px] uppercase text-ink/80">{item.name}</span>
        </span>
      ))}
    </div>
  );
}
