export const dynamic = "force-dynamic";

const TIMEOUT_MS = 120_000;

export async function POST(request: Request, context: { params: Promise<{ path: string[] }> }) {
  const path = (await context.params).path.join("/");
  if (path !== "calibrate") {
    return Response.json({ detail: "Unsupported capacity endpoint" }, { status: 400, headers: { "Cache-Control": "no-store" } });
  }
  const headers: Record<string, string> = { Accept: "application/json", "Content-Type": "application/json" };
  const token = process.env.MARKET_MIND_API_TOKEN?.trim();
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: string;
  try {
    body = await request.text();
    if (body.length > 500_000) {
      return Response.json({ detail: "Capacity payload too large" }, { status: 413, headers: { "Cache-Control": "no-store" } });
    }
    JSON.parse(body);
  } catch {
    return Response.json({ detail: "Request body must be valid JSON" }, { status: 400, headers: { "Cache-Control": "no-store" } });
  }
  const base = process.env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  if (!base) {
    return Response.json({ detail: "MARKET_MIND_API_URL is not configured" }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const upstream = await fetch(`${base}/api/research/capacity/${path}`, {
      method: "POST", headers, body, cache: "no-store", signal: controller.signal,
    });
    const payload = await upstream.json().catch(() => null);
    if (payload && JSON.stringify(payload).length > 5_000_000) {
      return Response.json({ detail: "Capacity response too large" }, { status: 502, headers: { "Cache-Control": "no-store" } });
    }
    return Response.json(
      payload ?? { detail: `Capacity API returned HTTP ${upstream.status}` },
      { status: upstream.ok ? 200 : upstream.status, headers: { "Cache-Control": "no-store" } },
    );
  } catch (error) {
    return Response.json(
      { detail: error instanceof Error && error.name === "AbortError" ? "Capacity API timed out" : "Capacity API is unreachable" },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  } finally {
    clearTimeout(timer);
  }
}
