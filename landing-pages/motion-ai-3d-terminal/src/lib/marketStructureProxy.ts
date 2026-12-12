/**
 * Testable implementation of the market-structure proxy.
 *
 * The route layer is a one-line adapter. This module owns the security
 * boundary: when the terminal holds a backend token, only an operator may
 * spend it; malformed requests are rejected before any upstream call.
 */
import { operatorAuthorized } from "./operatorGate.ts";

const TIMEOUT_MS = 8000;
const MAX_BARS = 500;

type StructureRequest = {
  high?: unknown;
  low?: unknown;
  close?: unknown;
  swing_length?: unknown;
};

function validSeries(value: unknown): value is number[] {
  return Array.isArray(value)
    && value.length >= 3
    && value.length <= MAX_BARS
    && value.every((item) => typeof item === "number" && Number.isFinite(item));
}

/**
 * Server-side, read-only proxy for the deterministic market-structure
 * calculation. The browser sends OHLC arrays; provider credentials and the
 * backend token never enter the browser bundle. No order path exists here.
 */
export async function handleMarketStructureRequest(
  request: Request,
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
): Promise<Response> {
  const base = env.MARKET_MIND_API_URL?.replace(/\/$/, "");
  if (!base) {
    return Response.json(
      { detail: "MARKET_MIND_API_URL is not configured" },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  }

  // When the terminal holds a backend API token, this POST is a credentialed
  // proxy request even though the calculation itself is deterministic. Require
  // the operator credential so anonymous callers cannot spend that authority.
  const backendToken = env.MARKET_MIND_API_TOKEN?.trim();
  if (backendToken && !operatorAuthorized(request.headers, env)) {
    return Response.json(
      { detail: "Operator authorization required for token-bearing research requests." },
      { status: 403, headers: { "Cache-Control": "no-store" } },
    );
  }

  let body: StructureRequest;
  try {
    body = (await request.json()) as StructureRequest;
  } catch {
    return Response.json(
      { detail: "Request body must be valid JSON" },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }

  const swingLength = body.swing_length ?? 3;
  if (
    !validSeries(body.high)
    || !validSeries(body.low)
    || !validSeries(body.close)
    || body.high.length !== body.low.length
    || body.high.length !== body.close.length
    || typeof swingLength !== "number"
    || !Number.isInteger(swingLength)
    || swingLength < 1
    || swingLength > 100
  ) {
    return Response.json(
      { detail: "high, low and close must be equal-length numeric arrays; swing_length must be 1-100" },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const headers: Record<string, string> = {
      Accept: "application/json",
      "Content-Type": "application/json",
    };
    if (backendToken) headers.Authorization = `Bearer ${backendToken}`;

    const upstream = await fetchImpl(`${base}/api/research/market-structure`, {
      method: "POST",
      headers,
      cache: "no-store",
      signal: controller.signal,
      body: JSON.stringify({
        high: body.high,
        low: body.low,
        close: body.close,
        swing_length: swingLength,
      }),
    });
    const payload = await upstream.json().catch(() => null);
    if (!upstream.ok) {
      const detail = payload && typeof payload.detail === "string"
        ? payload.detail
        : `Research API returned HTTP ${upstream.status}`;
      return Response.json(
        { detail },
        { status: upstream.status, headers: { "Cache-Control": "no-store" } },
      );
    }
    return Response.json(payload, {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const detail = error instanceof Error && error.name === "AbortError"
      ? "Research API request timed out"
      : "Research API is unreachable";
    return Response.json(
      { detail },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  } finally {
    clearTimeout(timer);
  }
}
