import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const maxDuration = 12;

const MAX_CODE_BYTES = 20 * 1024;

export async function POST(request: NextRequest) {
  const runnerUrl = process.env.PYTHON_RUNNER_URL;
  const runnerToken = process.env.PYTHON_RUNNER_TOKEN;
  if (!runnerUrl || !runnerToken) {
    return NextResponse.json(
      { ok: false, error: "Python runner is not configured. Set PYTHON_RUNNER_URL and PYTHON_RUNNER_TOKEN on the server." },
      { status: 503 },
    );
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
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
    const response = await fetch(endpoint, {
      method: "POST",
      headers: {
        authorization: `Bearer ${runnerToken}`,
        "content-type": "application/json",
      },
      body: JSON.stringify({ code }),
      cache: "no-store",
      signal: controller.signal,
    });
    const payload = await response.json().catch(() => ({ ok: false, error: "Invalid runner response." }));
    return NextResponse.json(payload, { status: response.status });
  } catch (error) {
    const message = error instanceof Error && error.name === "AbortError"
      ? "Python execution service timed out."
      : "Python execution service is unavailable.";
    return NextResponse.json({ ok: false, error: message }, { status: 503 });
  } finally {
    clearTimeout(timeout);
  }
}
