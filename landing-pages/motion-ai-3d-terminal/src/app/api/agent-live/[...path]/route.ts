export const dynamic = "force-dynamic";

const TIMEOUT_MS = 120_000;
const MAX_REQUEST_BYTES = 500_000;
const MAX_RESPONSE_BYTES = 5_000_000;

const GET_OK = /^(telemetry|skills|workers\/worker_\d{3}|tasks\/[a-f0-9-]{36}(?:\/diagnostics)?)$/;
const POST_OK = /^(workers\/worker_\d{3}\/(health|heartbeat)|tasks(?:\/dispatch)?|activate\/cohort|collaborate|recover|supervisor\/[a-f0-9-]{36}\/delegate)$/;

function authorize(method: "GET" | "POST", path: string): string | null {
  if (!(method === "GET" ? GET_OK : POST_OK).test(path)) return null;
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  if (!base) return "MARKET_MIND_API_URL is not configured";
  return `${base}/api/agent-live/${path}`;
}

async function proxy(method: "GET" | "POST", path: string, request: Request): Promise<Response> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = process.env.MARKET_MIND_API_TOKEN?.trim();
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: string | undefined;
  if (method === "POST") {
    headers["Content-Type"] = "application/json";
    try {
      body = await request.text();
      if (body.length > MAX_REQUEST_BYTES) {
        return Response.json({ detail: "Agent runtime payload too large" }, { status: 413, headers: { "Cache-Control": "no-store" } });
      }
      JSON.parse(body);
    } catch {
      return Response.json({ detail: "Request body must be valid JSON" }, { status: 400, headers: { "Cache-Control": "no-store" } });
    }
  }
  const target = authorize(method, path);
  if (target === null) {
    return Response.json({ detail: "Unsupported agent runtime endpoint" }, { status: 400, headers: { "Cache-Control": "no-store" } });
  }
  if (!target.startsWith("http")) {
    return Response.json({ detail: target }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const upstream = await fetch(target, { method, headers, body, cache: "no-store", signal: controller.signal });
    const payload = await upstream.json().catch(() => null);
    if (payload && JSON.stringify(payload).length > MAX_RESPONSE_BYTES) {
      return Response.json({ detail: "Agent runtime response too large" }, { status: 502, headers: { "Cache-Control": "no-store" } });
    }
    return Response.json(
      payload ?? { detail: `Agent runtime API returned HTTP ${upstream.status}` },
      { status: upstream.ok ? 200 : upstream.status, headers: { "Cache-Control": "no-store" } },
    );
  } catch (error) {
    return Response.json(
      { detail: error instanceof Error && error.name === "AbortError" ? "Agent runtime API timed out" : "Agent runtime API is unreachable" },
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
