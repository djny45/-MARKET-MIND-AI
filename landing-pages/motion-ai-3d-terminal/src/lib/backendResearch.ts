/**
 * Server-only read-only client for the MARKET-MIND-AI research backend.
 *
 * The browser never receives the backend token or arbitrary upstream URLs.
 * Callers must pass an allowlisted backend path; no broker, wallet, order or
 * signing operation is exposed here.
 */

export type BackendJsonResult = {
  ok: boolean;
  status: number;
  payload: unknown;
};

const DEFAULT_TIMEOUT_MS = 8000;

function backendBase(): string {
  return process.env.MARKET_MIND_API_URL?.replace(/\/$/, "") ?? "";
}

function timeoutMs(): number {
  const configured = Number(process.env.MARKET_MIND_API_TIMEOUT_MS ?? DEFAULT_TIMEOUT_MS);
  return Number.isFinite(configured) && configured > 0 ? configured : DEFAULT_TIMEOUT_MS;
}

/** Fetch one allowlisted backend path and return its JSON payload. */
export async function getBackendJson(
  path: string,
  params: Record<string, string> = {},
): Promise<BackendJsonResult> {
  if (!path.startsWith("/api/") || path.includes("..")) {
    return {
      ok: false,
      status: 400,
      payload: { status: "unavailable", detail: "Invalid backend research path" },
    };
  }
  const base = backendBase();
  if (!base) {
    return {
      ok: false,
      status: 503,
      payload: {
        status: "unavailable",
        detail: "MARKET_MIND_API_URL is not configured",
      },
    };
  }

  const query = new URLSearchParams(params);
  const suffix = query.size ? `?${query.toString()}` : "";
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs());
  try {
    const headers: Record<string, string> = { Accept: "application/json" };
    const token = process.env.MARKET_MIND_API_TOKEN?.trim();
    if (token) headers.Authorization = `Bearer ${token}`;
    const vercelBypass = process.env.MARKET_MIND_VERCEL_BYPASS?.trim();
    if (vercelBypass) headers["x-vercel-protection-bypass"] = vercelBypass;

    const response = await fetch(`${base}${path}${suffix}`, {
      headers,
      cache: "no-store",
      signal: controller.signal,
    });
    const payload = await response.json().catch(() => null);
    return { ok: response.ok, status: response.status, payload };
  } catch (error) {
    const detail = error instanceof Error && error.name === "AbortError"
      ? "Research API request timed out"
      : "Research API is unreachable";
    return {
      ok: false,
      status: 503,
      payload: { status: "unavailable", detail },
    };
  } finally {
    clearTimeout(timer);
  }
}

/** Convert a backend result to a no-store browser response. */
export function backendJsonResponse(result: BackendJsonResult): Response {
  const payload = result.payload ?? {
    status: "unavailable",
    detail: `Backend returned HTTP ${result.status} without a JSON payload`,
  };
  return Response.json(payload, {
    status: result.ok ? 200 : result.status,
    headers: { "Cache-Control": "no-store" },
  });
}