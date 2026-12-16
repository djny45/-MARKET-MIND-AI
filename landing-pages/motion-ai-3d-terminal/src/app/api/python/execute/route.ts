import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const maxDuration = 12;

const MAX_CODE_BYTES = 20 * 1024;

async function readBoundedBody(request: NextRequest): Promise<unknown> {
  const declaredLength = Number(request.headers.get("content-length") ?? "0");
  if (Number.isFinite(declaredLength) && declaredLength > MAX_CODE_BYTES + 256) {
    throw new Error("BODY_TOO_LARGE");
  }
  if (!request.body) throw new Error("INVALID_BODY");
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > MAX_CODE_BYTES + 256) {
        await reader.cancel();
        throw new Error("BODY_TOO_LARGE");
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const bytes = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  try {
    return JSON.parse(new TextDecoder().decode(bytes)) as unknown;
  } catch {
    throw new Error("INVALID_JSON");
  }
}

export async function POST(request: NextRequest) {
  // Fail closed until an operator explicitly enables execution after putting
  // the terminal behind an authenticated private-access boundary (e.g. SSO).
  if (process.env.PYTHON_RUNNER_ENABLED !== "true") {
    return NextResponse.json({ ok: false, error: "Python execution is disabled by the operator." }, { status: 503 });
  }

  const runnerUrl = process.env.PYTHON_RUNNER_URL;
  const runnerToken = process.env.PYTHON_RUNNER_TOKEN;
  const allowedOrigin = process.env.PYTHON_RUNNER_ALLOWED_ORIGIN;
  if (!runnerUrl || !runnerToken || !allowedOrigin) {
    return NextResponse.json(
      { ok: false, error: "Python runner is not fully configured on the server." },
      { status: 503 },
    );
  }

  let configuredOrigin: string;
  try {
    configuredOrigin = new URL(allowedOrigin).origin;
  } catch {
    return NextResponse.json({ ok: false, error: "Python runner origin configuration is invalid." }, { status: 503 });
  }
  const requestOrigin = request.headers.get("origin");
  if (!requestOrigin || requestOrigin !== configuredOrigin) {
    return NextResponse.json({ ok: false, error: "Cross-origin execution requests are denied." }, { status: 403 });
  }

  let body: unknown;
  try {
    body = await readBoundedBody(request);
  } catch (error) {
    const reason = error instanceof Error ? error.message : "INVALID_BODY";
    if (reason === "BODY_TOO_LARGE") {
      return NextResponse.json({ ok: false, error: "Request exceeds the execution input limit." }, { status: 413 });
    }
    return NextResponse.json({ ok: false, error: "Invalid JSON request." }, { status: 400 });
  }

  const code = typeof body === "object" && body !== null && "code" in body
    ? (body as { code?: unknown }).code
    : null;
  if (typeof code !== "string" || !code.trim()) {
    return NextResponse.json({ ok: false, error: "A non-empty Python source string is required." }, { status: 400 });
  }
  if (Buffer.byteLength(code, "utf8") > MAX_CODE_BYTES) {
    return NextResponse.json({ ok: false, error: "Source exceeds the 20 KB execution limit." }, { status: 413 });
  }

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 9_000);
  try {
    const endpoint = new URL("/v1/execute", runnerUrl);
    if (endpoint.protocol !== "https:" && endpoint.hostname !== "localhost" && endpoint.hostname !== "127.0.0.1") {
      return NextResponse.json({ ok: false, error: "Python runner must use HTTPS or loopback transport." }, { status: 503 });
    }
    const response = await fetch(endpoint, {
      method: "POST",
      headers: {
        authorization: `Bearer ${runnerToken}`,
        "content-type": "application/json",
      },
      body: JSON.stringify({ code }),
      cache: "no-store",
      redirect: "error",
      signal: controller.signal,
    });
    const payload = await response.json().catch(() => ({ ok: false, error: "Invalid runner response." }));
    return NextResponse.json(payload, { status: response.status, headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    const message = error instanceof Error && error.name === "AbortError"
      ? "Python execution service timed out."
      : "Python execution service is unavailable.";
    return NextResponse.json({ ok: false, error: message }, { status: 503 });
  } finally {
    clearTimeout(timeout);
  }
}
