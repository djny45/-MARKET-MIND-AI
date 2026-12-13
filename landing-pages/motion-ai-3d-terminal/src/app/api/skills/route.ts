export const dynamic = "force-dynamic";
const TIMEOUT_MS = 8000;

// Fixed approved Worker host (no caller input): read-only fallback catalog
// used only when the FastAPI backend is unconfigured or unreachable.
const WORKER_CATALOG_BASE = "https://market-mind-research-api.market-mind-research.workers.dev";

type WorkerSkill = {
  id?: unknown;
  description?: unknown;
  mode?: unknown;
  available?: unknown;
  requires_external_tools?: unknown;
};

function mapWorkerSkills(payload: unknown) {
  const rows = (payload as { skills?: unknown })?.skills;
  if (!Array.isArray(rows)) return null;
  const skills = rows
    .filter((row): row is WorkerSkill => !!row && typeof row === "object")
    .filter((row) => typeof row.id === "string" && row.id)
    .map((row) => ({
      id: row.id as string,
      description: typeof row.description === "string" ? row.description : "",
      path: "",
      available: row.available === true || row.available === 1,
      mode: typeof row.mode === "string" ? row.mode : "catalog_only",
      requires_external_tools: row.requires_external_tools === true || row.requires_external_tools === 1,
      broker_execution: false,
      workflow_activation: false,
    }));
  const execution = (payload as { execution?: unknown })?.execution;
  return {
    status: "available",
    count: skills.length,
    skills,
    source: "cloudflare-worker-catalog",
    execution: execution && typeof execution === "object" ? execution : { paper_trading: false, broker_execution: false },
  };
}

async function fetchWorkerCatalog() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    // Worker catalog paginates (100/page); walk pages until the advertised
    // total is collected so the library shows the complete catalog.
    const collected: unknown[] = [];
    let total: number | null = null;
    let execution: unknown;
    for (let page = 1; page <= 10; page += 1) {
      const upstream = await fetch(`${WORKER_CATALOG_BASE}/api/skills?limit=100&page=${page}`, {
        method: "GET",
        headers: { Accept: "application/json" },
        cache: "no-store",
        signal: controller.signal,
      });
      if (!upstream.ok) return collected.length ? mapWorkerSkills({ skills: collected, execution }) : null;
      const payload = await upstream.json().catch(() => null);
      const rows = (payload as { skills?: unknown })?.skills;
      if (!Array.isArray(rows) || !rows.length) break;
      collected.push(...rows);
      const declared = (payload as { count?: unknown })?.count;
      if (typeof declared === "number" && declared > 0) total = declared;
      execution = (payload as { execution?: unknown })?.execution ?? execution;
      if (total !== null && collected.length >= total) break;
    }
    return collected.length ? mapWorkerSkills({ skills: collected, execution }) : null;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/** Read-only server proxy for the research skill catalog (backend first, Worker catalog fallback). */
export async function GET() {
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    if (base) {
      const headers: Record<string, string> = { Accept: "application/json" };
      const token = process.env.MARKET_MIND_API_TOKEN?.trim();
      if (token) headers.Authorization = `Bearer ${token}`;
      const upstream = await fetch(`${base}/api/skills`, {
        method: "GET", headers, cache: "no-store", signal: controller.signal,
      });
      const payload = await upstream.json().catch(() => null);
      if (upstream.ok && payload && Array.isArray(payload.skills)) {
        return Response.json(payload, { headers: { "Cache-Control": "no-store" } });
      }
    }
    const fallback = await fetchWorkerCatalog();
    if (fallback) {
      return Response.json(fallback, { headers: { "Cache-Control": "no-store" } });
    }
    return Response.json(
      { status: "unavailable", detail: "Skill catalog unavailable from backend and Worker fallback", count: 0, skills: [] },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  } catch {
    const fallback = await fetchWorkerCatalog();
    if (fallback) {
      return Response.json(fallback, { headers: { "Cache-Control": "no-store" } });
    }
    return Response.json(
      { status: "unavailable", detail: "Skill API is unreachable", count: 0, skills: [] },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  } finally {
    clearTimeout(timer);
  }
}
