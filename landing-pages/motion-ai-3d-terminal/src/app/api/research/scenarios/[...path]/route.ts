export const dynamic = "force-dynamic";

const TIMEOUT_MS = 120_000;

function authorize(method: "GET" | "POST", path: string) {
  const getOk = method === "GET" && path === "status";
  const postOk = method === "POST" && (path === "simulate" || path === "validate" || /^agent\/[a-z0-9_]+$/.test(path));
  if (!getOk && !postOk) return null;
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  return base ? `${base}/api/research/scenarios/${path}` : "MARKET_MIND_API_URL is not configured";
}

async function proxy(method: "GET" | "POST", path: string, request: Request): Promise<Response> {
  const target = authorize(method, path);
  if (target === null) {
    return Response.json({ detail: "Unsupported scenario endpoint" }, { status: 400, headers: { "Cache-Control": "no-store" } });
  }
  if (typeof target !== "string") {
    return Response.json({ detail: target }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = process.env.MARKET_MIND_API_TOKEN?.trim();
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: string | undefined;
  if (method === "POST") {
    headers["Content-Type"] = "application/json";
    try {
      const text = await request.text();
      if (text.length > 500_000) {
        return Response.json({ detail: "Scenario payload too large" }, { status: 413, headers: { "Cache-Control": "no-store" } });
      }
      JSON.parse(text);
      body = text;
    } catch {
      return Response.json({ detail: "Request body must be valid JSON" }, { status: 400, headers: { "Cache-Control": "no-store" } });
    }
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const upstream = await fetch(target, {
      method, headers, body, cache: "no-store", signal: controller.signal,
    });
    const payload = await upstream.json().catch(() => null);
    if (payload && JSON.stringify(payload).length > 5_000_000) {
      return Response.json({ detail: "Scenario response too large" }, { status: 502, headers: { "Cache-Control": "no-store" } });
    }
    return Response.json(
      payload ?? { detail: `Scenario API returned HTTP ${upstream.status}` },
      { status: upstream.ok ? 200 : upstream.status, headers: { "Cache-Control": "no-store" } },
    );
  } catch (error) {
    return Response.json(
      { detail: error instanceof Error && error.name === "AbortError" ? "Scenario API timed out" : "Scenario API is unreachable" },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  } finally {
    clearTimeout(timer);
  }
}

export async function GET(request: Request, context: { params: Promise<{ path: string[] }> }) {
  return proxy("GET", (await context.params).path.join("/"), request);
}

export async function POST(request: Request, context: { params: Promise<{ path: string[] }> }) {
  return proxy("POST", (await context.params).path.join("/"), request);
}
