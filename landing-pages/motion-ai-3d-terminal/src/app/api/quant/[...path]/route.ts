export const dynamic = "force-dynamic";

const TIMEOUT_MS = 120_000;

function authorize(method: "GET" | "POST", segments: string[]) {
  const path = segments.join("/");
  const getOk = method === "GET" && (
    path === "capabilities" || path === "concepts" || path === "datasets"
    || /^concepts\/[a-z0-9-]+$/.test(path) || path === "datasets/history"
  );
  const postOk = method === "POST" && (path === "run" || path === "export" || /^method\/[a-z_]+$/.test(path));
  if (!getOk && !postOk) return null;
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  if (!base) return "MARKET_MIND_API_URL is not configured";
  return `${base}/api/quant/${path}`;
}

async function proxy(method: "GET" | "POST", segments: string[], request: Request): Promise<Response> {
  const target = authorize(method, segments);
  if (target === null) {
    return Response.json({ detail: "Unsupported quant research endpoint" }, { status: 400, headers: { "Cache-Control": "no-store" } });
  }
  if (typeof target !== "string") {
    return Response.json({ detail: target }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }
  const url = new URL(target);
  if (method === "GET" && segments.join("/") === "datasets/history") {
    const incoming = new URL(request.url).searchParams;
    const allowed = new Set(["symbol", "interval", "limit", "min_observations", "max_age_seconds", "market_group", "allow_provider_fetch"]);
    incoming.forEach((value, key) => { if (allowed.has(key)) url.searchParams.set(key, value); });
  }
  const headers: Record<string, string> = { Accept: "*/*" };
  const token = process.env.MARKET_MIND_API_TOKEN?.trim();
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: string | undefined;
  if (method === "POST") {
    headers["Content-Type"] = "application/json";
    try {
      const text = await request.text();
      if (text.length > 500_000) {
        return Response.json({ detail: "Research payload too large" }, { status: 413, headers: { "Cache-Control": "no-store" } });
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
    const upstream = await fetch(url.toString(), {
      method, headers, body, cache: "no-store", signal: controller.signal,
    });
    if (!upstream.ok) {
      const detail = await upstream.json().catch(() => ({ detail: `Research API returned HTTP ${upstream.status}` }));
      return Response.json(detail, { status: upstream.status, headers: { "Cache-Control": "no-store" } });
    }
    if (segments.join("/") === "export") {
      const bytes = await upstream.arrayBuffer();
      return new Response(bytes, {
        status: 200,
        headers: {
          "Content-Type": upstream.headers.get("content-type") ?? "application/octet-stream",
          "Content-Disposition": upstream.headers.get("content-disposition") ?? 'attachment; filename="quant-research-report"',
          "Cache-Control": "no-store",
        },
      });
    }
    const payload = await upstream.json().catch(() => null);
    if (payload && JSON.stringify(payload).length > 5_000_000) {
      return Response.json({ detail: "Research response too large" }, { status: 502, headers: { "Cache-Control": "no-store" } });
    }
    return Response.json(payload ?? { detail: "Invalid research response" }, { status: 200, headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    const detail = error instanceof Error && error.name === "AbortError"
      ? "Research API request timed out" : "Research API is unreachable";
    return Response.json({ detail }, { status: 503, headers: { "Cache-Control": "no-store" } });
  } finally {
    clearTimeout(timer);
  }
}

export async function GET(request: Request, context: { params: Promise<{ path: string[] }> }) {
  return proxy("GET", (await context.params).path, request);
}

export async function POST(request: Request, context: { params: Promise<{ path: string[] }> }) {
  return proxy("POST", (await context.params).path, request);
}
