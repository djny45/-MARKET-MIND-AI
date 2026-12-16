import test from "node:test";
import assert from "node:assert/strict";
import { NextRequest } from "next/server";

process.env.PYTHON_RUNNER_ENABLED = "false";
const route = await import("../src/app/api/python/execute/route.ts");

function request(body, origin = "https://terminal.test") {
  return new NextRequest("https://terminal.test/api/python/execute", {
    method: "POST",
    headers: { "content-type": "application/json", ...(origin ? { origin } : {}) },
    body,
  });
}

test("execution fails closed until operator enables it", async () => {
  process.env.PYTHON_RUNNER_ENABLED = "false";
  const response = await route.POST(request(JSON.stringify({ code: "print(1)" })));
  assert.equal(response.status, 503);
  assert.equal((await response.json()).ok, false);
});

test("execution requires runner config and a configured same-origin", async () => {
  process.env.PYTHON_RUNNER_ENABLED = "true";
  delete process.env.PYTHON_RUNNER_URL;
  delete process.env.PYTHON_RUNNER_TOKEN;
  delete process.env.PYTHON_RUNNER_ALLOWED_ORIGIN;
  const missing = await route.POST(request(JSON.stringify({ code: "print(1)" })));
  assert.equal(missing.status, 503);

  process.env.PYTHON_RUNNER_URL = "https://runner.private";
  process.env.PYTHON_RUNNER_TOKEN = "x".repeat(40);
  process.env.PYTHON_RUNNER_ALLOWED_ORIGIN = "https://terminal.test";
  const crossOrigin = await route.POST(request(JSON.stringify({ code: "print(1)" }), "https://attacker.test"));
  assert.equal(crossOrigin.status, 403);
});

test("configured runner receives only bounded source through server-side bearer auth", async () => {
  process.env.PYTHON_RUNNER_ENABLED = "true";
  process.env.PYTHON_RUNNER_URL = "https://runner.private";
  process.env.PYTHON_RUNNER_TOKEN = "runner-secret-value-that-is-not-in-browser";
  process.env.PYTHON_RUNNER_ALLOWED_ORIGIN = "https://terminal.test";
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init });
    return Response.json({ ok: true, stdout: "hello", exitCode: 0, durationMs: 8 });
  };
  try {
    const response = await route.POST(request(JSON.stringify({ code: "print('hello')" })));
    assert.equal(response.status, 200);
    assert.equal((await response.json()).stdout, "hello");
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "https://runner.private/v1/execute");
    assert.equal(calls[0].init.headers.authorization, `Bearer ${process.env.PYTHON_RUNNER_TOKEN}`);
    assert.equal(calls[0].init.redirect, "error");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("invalid JSON and oversized source are rejected before contacting runner", async () => {
  process.env.PYTHON_RUNNER_ENABLED = "true";
  process.env.PYTHON_RUNNER_URL = "https://runner.private";
  process.env.PYTHON_RUNNER_TOKEN = "x".repeat(40);
  process.env.PYTHON_RUNNER_ALLOWED_ORIGIN = "https://terminal.test";
  const originalFetch = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async () => { calls += 1; return Response.json({ ok: true }); };
  try {
    const invalid = await route.POST(request("{"));
    assert.equal(invalid.status, 400);
    const oversized = await route.POST(request(JSON.stringify({ code: "x".repeat(21 * 1024) })));
    assert.equal(oversized.status, 413);
    assert.equal(calls, 0);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
