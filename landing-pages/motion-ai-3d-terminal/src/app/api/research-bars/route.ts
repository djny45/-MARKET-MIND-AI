import { createHash, timingSafeEqual } from "node:crypto";
import {
  ALLOWED_INTERVALS,
  DEFAULT_INTERVAL,
  ingestResearchBars,
  parseSymbols,
  readResearchBars,
} from "../../../lib/researchBars.ts";
import { refreshAuthorized } from "../../../lib/operatorGate";

export const dynamic = "force-dynamic";

function intervalFrom(request: Request): string | null {
  const interval = new URL(request.url).searchParams.get("interval") ?? DEFAULT_INTERVAL;
  return ALLOWED_INTERVALS.has(interval) ? interval : null;
}

/**
 * Constant-time comparison. Hashing first avoids revealing token length and
 * guarantees equal-length Buffers for timingSafeEqual.
 */
function operatorTokenMatches(expected: string, supplied: string): boolean {
  const expectedDigest = createHash("sha256").update(expected).digest();
  const suppliedDigest = createHash("sha256").update(supplied).digest();
  return timingSafeEqual(expectedDigest, suppliedDigest);
}

function unauthorized() {
  return Response.json(
    { available: false, detail: "Ingestion is not authorized.", bars: [] },
    { status: 401, headers: { "Cache-Control": "no-store" } },
  );
}

function unsupportedInterval() {
  return Response.json(
    { available: false, detail: "Unsupported historical interval.", bars: [] },
    { status: 400, headers: { "Cache-Control": "no-store" } },
  );
}

/** Read-only proxy to Cloudflare D1 stored historical bars. */
export async function GET(request: Request) {
  const url = new URL(request.url);
  const interval = intervalFrom(request);
  if (!interval) return unsupportedInterval();

  // Ordinary reads must never trigger ingestion. A refresh=true read is an
  // explicit operator action and stays fail-closed behind the operator
  // credential; it still only reads stored D1 bars here — ingestion is the
  // separate POST operation below (MARKET_MIND_INGEST_TOKEN).
  const refresh = url.searchParams.get("refresh") === "true";
  if (refresh && !refreshAuthorized(request.headers)) {
    return Response.json(
      {
        status: "unavailable",
        bars: [],
        errors: [
          "Provider refresh requires operator authorization (x-terminal-operator-token). Stored research bars remain available without refresh.",
        ],
      },
      { status: 403, headers: { "Cache-Control": "no-store" } },
    );
  }
  const result = await readResearchBars(parseSymbols(url.searchParams.get("symbols")), interval);
  return Response.json(result, {
    status: 200,
    headers: { "Cache-Control": "no-store" },
  });
}

/**
 * Explicit ingestion trigger. The operator token authenticates the Next.js
 * route; the Worker validates its own independent bearer token. Neither token
 * is exposed to browser code.
 */
export async function POST(request: Request) {
  const expected = process.env.MARKET_MIND_INGEST_TOKEN?.trim();
  const supplied = request.headers.get("x-market-mind-ingest-token")?.trim();
  if (!expected || !supplied || !operatorTokenMatches(expected, supplied)) {
    return unauthorized();
  }

  const interval = intervalFrom(request);
  if (!interval) return unsupportedInterval();

  const url = new URL(request.url);
  const symbols = parseSymbols(url.searchParams.get("symbols"));
  if (symbols.length !== 1) {
    return Response.json(
      {
        available: false,
        detail: "Ingestion requires exactly one symbols query value, for example symbols=BTCUSD.",
        bars: [],
      },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return Response.json(
      { available: false, detail: "Ingestion payload must be valid JSON.", bars: [] },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }
  const bars = Array.isArray(body)
    ? body
    : body && typeof body === "object" && Array.isArray((body as { bars?: unknown }).bars)
      ? (body as { bars: unknown[] }).bars
      : null;
  if (!bars) {
    return Response.json(
      { available: false, detail: "Ingestion payload must contain a bars array.", bars: [] },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }
  const result = await ingestResearchBars(
    symbols,
    interval,
    bars,
  );
  // An empty successful ingest is still a success; only upstream failures are
  // Bad Gateway responses.
  const status = result.upstreamFailure ? 502 : 200;
  return Response.json(result, { status, headers: { "Cache-Control": "no-store" } });
}
