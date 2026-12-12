/**
 * Optional adapter to the existing MARKET-MIND-AI FastAPI research backend.
 *
 * This is deliberately separate from the vendored simulated engine. It is
 * disabled unless MARKET_MIND_API_URL is set; the landing page stays fully
 * runnable on its own. Only documented, read-only endpoints are used:
 *   GET /api/health, /api/providers/status, /api/workers,
 *       /api/integrations/status, /api/daily/status, /api/daily/schedule
 *
 * No broker, order-routing, wallet or trading endpoint is referenced.
 */
export type BackendStatus =
  | "disabled"
  | "connected"
  | "direct"
  | "unavailable"
  | "authentication_required";

export type IntegrationKeyStatus = {
  name: string;
  label: string;
  status: "configured" | "not_configured";
  credential_configured: boolean;
  connection_verified: boolean;
  env_vars: string[];
  purpose: string;
  boundary: string;
};

export type BackendSnapshot = {
  status: BackendStatus;
  detail?: string;
  checkedAt: string;
  workers?: number;
  providers?: string[];
  integrations?: IntegrationKeyStatus[];
  dataOrigin: "market-mind-backend" | "direct-public-providers" | "provider-unavailable";
};

const TIMEOUT_MS = Number(process.env.MARKET_MIND_API_TIMEOUT_MS ?? 5000);
const BASE = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "") ?? "";

export function isBackendConfigured(): boolean {
  return BASE.length > 0;
}

async function getJson(path: string, signal?: AbortSignal): Promise<unknown> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), Number.isFinite(TIMEOUT_MS) ? TIMEOUT_MS : 5000);
  const forward = () => controller.abort();
  signal?.addEventListener("abort", forward, { once: true });
  try {
    const headers: Record<string, string> = { Accept: "application/json" };
    const token = process.env.MARKET_MIND_API_TOKEN?.trim();
    if (token) headers.Authorization = `Bearer ${token}`;
    // Allow this server-side read-only probe to reach the protected Vercel preview.
    // The secret is stored only in the landing project environment, never sent to browsers.
    const vercelBypass = process.env.MARKET_MIND_VERCEL_BYPASS?.trim();
    if (vercelBypass) headers["x-vercel-protection-bypass"] = vercelBypass;
    const response = await fetch(`${BASE}${path}`, {
      headers,
      cache: "no-store",
      signal: controller.signal,
    });
    if (response.status === 401 || response.status === 403) {
      throw new Error("authentication_required");
    }
    if (!response.ok) throw new Error(`backend_http_${response.status}`);
    return await response.json();
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", forward);
  }
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : null;
}

/** Keyless reachability probe for the direct public-provider bridge. */
async function probeDirectProviders(signal?: AbortSignal): Promise<boolean> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  const forward = () => controller.abort();
  signal?.addEventListener("abort", forward, { once: true });
  try {
    const response = await fetch("https://data-api.binance.vision/api/v3/ping", {
      headers: { Accept: "application/json" },
      cache: "no-store",
      redirect: "error",
      signal: controller.signal,
    });
    return response.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", forward);
  }
}

/** Read-only health + inventory probe with bounded timeout and honest status. */
export async function probeMarketMindBackend(signal?: AbortSignal): Promise<BackendSnapshot> {
  const checkedAt = new Date().toISOString();
  if (!isBackendConfigured()) {
    // No backend configured: the direct public-provider bridge is the
    // data source when reachable; otherwise honestly disabled.
    return (await probeDirectProviders(signal))
      ? { status: "direct", checkedAt, dataOrigin: "direct-public-providers" }
      : { status: "disabled", checkedAt, dataOrigin: "provider-unavailable" };
  }
  try {
    const health = asRecord(await getJson("/api/health", signal));
    if (!health || health.status !== "ok") throw new Error("backend_unhealthy");
    const [workers, providers, integrations] = await Promise.all([
      getJson("/api/workers", signal).catch(() => null),
      getJson("/api/providers/status", signal).catch(() => null),
      getJson("/api/integrations/status", signal).catch(() => null),
    ]);
    const workerRecord = asRecord(workers);
    const providerRecord = asRecord(providers);
    const integrationRecord = asRecord(integrations);
    const integrationList: IntegrationKeyStatus[] = Array.isArray(integrationRecord?.integrations)
      ? (integrationRecord.integrations as unknown[])
          .map((item) => {
            const row = asRecord(item);
            if (!row || typeof row.name !== "string" || typeof row.label !== "string") return null;
            return {
              name: row.name,
              label: row.label,
              status: row.status === "configured" ? "configured" : "not_configured",
              credential_configured: row.credential_configured === true,
              connection_verified: row.connection_verified === true,
              env_vars: Array.isArray(row.env_vars)
                ? (row.env_vars as unknown[]).filter((value): value is string => typeof value === "string")
                : [],
              purpose: typeof row.purpose === "string" ? row.purpose : "",
              boundary: typeof row.boundary === "string" ? row.boundary : "",
            };
          })
          .filter((item): item is IntegrationKeyStatus => item !== null)
      : [];
    return {
      status: "connected",
      checkedAt,
      workers: typeof workerRecord?.count === "number" ? workerRecord.count : undefined,
      integrations: integrationList,
      providers: Array.isArray(providerRecord?.live_providers)
        ? (providerRecord.live_providers as unknown[]).filter((p): p is string => typeof p === "string")
        : Array.isArray(providerRecord?.available_adapters)
          ? (providerRecord.available_adapters as unknown[])
              .map((item) => asRecord(item)?.name)
              .filter((name): name is string => typeof name === "string")
          : undefined,
      dataOrigin: "market-mind-backend",
    };
  } catch (error) {
    const message = error instanceof Error ? error.message : "unknown";
    const status: BackendStatus =
      message === "authentication_required" ? "authentication_required" : "unavailable";
    // Backend unreachable/unhealthy (e.g. legacy Worker 405/health shape):
    // the direct public-provider bridge may still be serving verified
    // quotes, so report that honestly instead of a blanket unavailable.
    if (await probeDirectProviders(signal)) {
      return { status: "direct", detail: message.slice(0, 120), checkedAt, dataOrigin: "direct-public-providers" };
    }
    return { status, detail: message.slice(0, 120), checkedAt, dataOrigin: "provider-unavailable" };
  }
}
