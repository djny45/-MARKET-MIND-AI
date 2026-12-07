import { parseSymbols, readResearchBars } from "../../../lib/researchBars.ts";

export const dynamic = "force-dynamic";

const DEFAULT_INTERVAL = "4h";
const ALLOWED_INTERVALS = new Set(["15m", "1h", "4h", "1d"]);

function intervalFrom(request: Request): string | null {
  const interval = new URL(request.url).searchParams.get("interval") ?? DEFAULT_INTERVAL;
  return ALLOWED_INTERVALS.has(interval) ? interval : null;
}

/** Read-only proxy to Cloudflare D1 stored historical bars. */
export async function GET(request: Request) {
  const url = new URL(request.url);
  const interval = intervalFrom(request);
  if (!interval) {
    return Response.json({ available: false, detail: "Unsupported historical interval.", bars: [] }, {
      status: 400,
      headers: { "Cache-Control": "no-store" },
    });
  }

  const result = await readResearchBars(parseSymbols(url.searchParams.get("symbols")), interval);
  return Response.json(result, {
    status: 200,
    headers: { "Cache-Control": "no-store" },
  });
}

/**
 * Explicit ingestion trigger. Caller must supply a server-side operator token.
 * The Worker also validates its own API_TOKEN; the browser never receives it.
 */
export async function POST(request: Request) {
  const expected = process.env.MARKET_MIND_INGEST_TOKEN?.trim();
  const supplied = request.headers.get("x-market-mind-ingest-token")?.trim();
  if (!expected || !supplied || supplied.length !== expected.length) {
    return Response.json({ available: false, detail: "Ingestion is not authorized.", bars: [] }, {
      status: 401,
      headers: { "Cache-Control": "no-store" },
    });
  }
  let equal = 0;
  for (let i = 0; i < expected.length; i++) equal |= expected.charCodeAt(i) ^ supplied.charCodeAt(i);
  if (equal !== 0) {
    return Response.json({ available: false, detail: "Ingestion is not authorized.", bars: [] }, {
      status: 401,
      headers: { "Cache-Control": "no-store" },
    });
  }

  const url = new URL(request.url);
  const interval = intervalFrom(request);
  if (!interval) {
    return Response.json({ available: false, detail: "Unsupported historical interval.", bars: [] }, {
      status: 400,
      headers: { "Cache-Control": "no-store" },
    });
  }
  const result = await import("../../../lib/researchBars.ts").then(({ ingestResearchBars }) =>
    ingestResearchBars(parseSymbols(url.searchParams.get("symbols")), interval)
  );
  const status = result.available ? 200 : 502;
  return Response.json(result, { status, headers: { "Cache-Control": "no-store" } });
}
