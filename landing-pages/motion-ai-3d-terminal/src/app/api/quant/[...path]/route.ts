export const dynamic = "force-dynamic";

const TIMEOUT_MS = 15_000;

function forward(method: "GET" | "POST", segments: string[], body: string | null) {
  const path = segments.join("/");
  const getOk = method === "GET" && (
    path === "capabilities" || path === "concepts" || /^concepts\/[a-z0-9-]+$/.test(path)
  );
  const postOk = method === "POST" && (path === "run" || /^method\/[a-z_]+$/.test(path));
  if (!getOk && !postOk) {
    return Response.json({ detail: "Unsupported quant research endpoint" }, { status: 400, headers: { "Cache-Control": "no-store" } });
  }
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  if (!base) {
    return Response.json({ detail: "MARKET_MIND_API_URL is not configured" }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }
  return { url: `${base}/api/quant/${path}` };
}

async function proxy(
  method: "GET" | "POST",
  segments: string[],
  request: Request,
): Promise<Response> {
  const route = forward(method, segments, null);
  if (route instanceof Response) return route;
  const headers: Record<string, string> = { Accept: "application/json" };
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
    const upstream = await fetch(route.url, {
      method,
      headers,
      body,
      cache: "no-store",
      signal: controller.signal,
    });
    const payload = await upstream.json().catch(() => null);
    return Response.json(
      payload ?? { detail: `Research API returned HTTP ${upstream.status}` },
      { status: upstream.ok ? 200 : upstream.status, headers: { "Cache-Control": "no-store" } },
    );
  } catch (error) {
    const detail = error instanceof Error && error.name === "AbortError"
      ? "Research API request timed out" : "Research API is unreachable";
    return Response.json({ detail }, { status: 503, headers: { "Cache-Control": "no-store" } });
  } finally {
    clearTimeout(timer);
  }
}

export async function GET(
  _request: Request,
  context: { params: Promise<{ path: string[] }> },
) {
  const { path } = await context.params;
  return proxy("GET", path, _request);
}

export async function POST(
  request: Request,
  context: { params: Promise<{ path: string[] }> },
) {
  const { path } = await context.params;
  return proxy("POST", path, request);
}
