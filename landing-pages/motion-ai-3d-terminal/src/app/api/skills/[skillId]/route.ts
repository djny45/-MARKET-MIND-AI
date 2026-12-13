export const dynamic = "force-dynamic";
const TIMEOUT_MS = 8000;

// Fixed approved Worker host (no caller input): read-only fallback used
// only when the FastAPI backend is unconfigured or unreachable.
const WORKER_CATALOG_BASE = "https://market-mind-research-api.market-mind-research.workers.dev";

async function fetchWorkerSkill(skillId: string) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const upstream = await fetch(`${WORKER_CATALOG_BASE}/api/skills/${encodeURIComponent(skillId)}`, {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: controller.signal,
    });
    const payload = await upstream.json().catch(() => null);
    if (!payload || typeof payload !== "object") return null;
    return { payload, ok: upstream.ok, status: upstream.status };
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/** Read-only server proxy; backend resolves only allowlisted skill IDs (Worker catalog fallback). */
export async function GET(
  _request: Request,
  context: { params: Promise<{ skillId: string }> },
) {
  const { skillId } = await context.params;
  if (!/^[a-z0-9][a-z0-9-]{0,95}$/.test(skillId)) {
    return Response.json({ detail: "Invalid skill identifier" }, { status: 400 });
  }
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  if (base) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
    try {
      const headers: Record<string, string> = { Accept: "application/json" };
      const token = process.env.MARKET_MIND_API_TOKEN?.trim();
      if (token) headers.Authorization = `Bearer ${token}`;
      const upstream = await fetch(`${base}/api/skills/${encodeURIComponent(skillId)}`, {
        method: "GET", headers, cache: "no-store", signal: controller.signal,
      });
      const payload = await upstream.json().catch(() => null);
      if (payload && typeof payload === "object") {
        return Response.json(payload, {
          status: upstream.ok ? 200 : upstream.status,
          headers: { "Cache-Control": "no-store" },
        });
      }
    } catch {
      // Fall through to the Worker catalog fallback below.
    } finally {
      clearTimeout(timer);
    }
  }
  const fallback = await fetchWorkerSkill(skillId);
  if (fallback) {
    return Response.json(fallback.payload, {
      status: fallback.ok ? 200 : fallback.status,
      headers: { "Cache-Control": "no-store" },
    });
  }
  return Response.json({ detail: "Skill API is unreachable" }, {
    status: 503, headers: { "Cache-Control": "no-store" },
  });
}
