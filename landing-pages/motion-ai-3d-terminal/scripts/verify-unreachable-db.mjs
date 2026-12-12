#!/usr/bin/env node
/**
 * Regression: an unreachable DATABASE_URL must not hang browser-facing routes.
 * Every DB-dependent unavailable dataset must fail closed with empty results;
 * the template registry is DB-independent and stays bounded/available.
 * Uses RFC 5737 TEST-NET space and a bounded database timeout.
 */
import { spawn } from "node:child_process";

const PORT = 3125;
const BASE = `http://127.0.0.1:${PORT}`;
const DEADLINE_MS = 12_000;
const DATABASE_URL = "postgresql://probe:probe@203.0.113.1:5432/unreachable";
const failures = [];
function check(name, ok, detail = "") {
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
  if (!ok) failures.push(name);
}
async function waitForServer() {
  for (let i = 0; i < 40; i += 1) {
    try { const r = await fetch(`${BASE}/icon.svg`, { signal: AbortSignal.timeout(1000) }); if (r.ok) return; }
    catch {}
    await new Promise(resolve => setTimeout(resolve, 200));
  }
  throw new Error("server did not start");
}
async function timed(path, init) {
  const started = Date.now();
  const response = await fetch(`${BASE}${path}`, { ...init, signal: AbortSignal.timeout(DEADLINE_MS), cache: "no-store" });
  const text = await response.text();
  return { status: response.status, ms: Date.now() - started, text };
}
function parseJson(text) { try { return JSON.parse(text); } catch { return null; } }

const child = spawn("npm", ["run", "start", "--", "-p", String(PORT)], {
  env: { ...process.env, DATABASE_URL, DATABASE_TIMEOUT_MS: "3000" },
  stdio: ["ignore", "pipe", "pipe"],
  detached: true,
});
let serverLog = "";
child.stdout.on("data", chunk => { serverLog += chunk.toString(); });
child.stderr.on("data", chunk => { serverLog += chunk.toString(); });

const routes = [
  { path: "/", kind: "html" },
  { path: "/api/market", kind: "market" },
  { path: "/api/health", kind: "health" },
  { path: "/api/agents", kind: "agents" },
  { path: "/api/agents/1", kind: "detail" },
  { path: "/api/signals", kind: "signals" },
  { path: "/api/scan", kind: "scan", init: { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ count: 3 }) } },
];

try {
  await waitForServer();
  for (const route of routes) {
    try {
      const result = await timed(route.path, route.init);
      check(`${route.path} responds within ${DEADLINE_MS}ms`, result.ms < DEADLINE_MS, `${result.ms}ms status=${result.status}`);
      if (route.kind === "html") {
        check("homepage shows an explicit unavailable state", /market data unavailable|NO VERIFIED QUOTE/i.test(result.text));
        check("homepage has no boot screen", !result.text.includes("awaiting database handshake"));
      } else {
        const body = parseJson(result.text);
        if (route.kind === "health") {
          check("health reports unavailable, not connected", body?.database === "unavailable", `database=${body?.database}`);
          check("health never claims ok", body?.ok === false);
        } else if (route.kind === "market") {
          check("market API returns unavailable", result.status === 503 && body?.unavailable === true, `status=${result.status}`);
          check("market API origin is provider-unavailable", body?.dataOrigin === "provider-unavailable", `origin=${body?.dataOrigin}`);
          check("market API publishes no instruments/signals/agents", Array.isArray(body?.instruments) && body.instruments.length === 0 && Array.isArray(body?.signals) && body.signals.length === 0 && body?.agents?.total === 0);
        } else if (route.kind === "agents") {
          // Template registry is DB-independent by design: with an unreachable
          // database it still serves bounded template profiles (status
          // "template", null performance) instead of hanging or failing.
          check("agent list serves templates without the database", result.status === 200 && body?.total === 550, `status=${result.status} total=${body?.total}`);
          check("agent templates carry no invented performance", Array.isArray(body?.items) && body.items.every((item) => item.status === "template" && item.accuracy === null && item.pnl === null));
        } else if (route.kind === "detail") {
          check("agent detail resolves template without the database", result.status === 200 && body?.status === "template" && body?.accuracy === null, `status=${result.status}`);
        } else if (route.kind === "signals") {
          check("signal API returns unavailable", result.status === 503 && body?.unavailable === true, `status=${result.status}`);
          check("signal API returns no rows", Array.isArray(body?.signals) && body.signals.length === 0);
        } else if (route.kind === "scan") {
          check("scan endpoint cannot create records", result.status === 503 && body?.unavailable === true, `status=${result.status}`);
          check("scan endpoint returns no signals", Array.isArray(body?.signals) && body.signals.length === 0);
        }
      }
    } catch (error) {
      check(`${route.path} responds within ${DEADLINE_MS}ms`, false, error instanceof Error ? error.message : String(error));
    }
  }
} finally {
  try { process.kill(-child.pid, "SIGTERM"); } catch { child.kill("SIGTERM"); }
  child.stdout.destroy();
  child.stderr.destroy();
}
if (failures.length) {
  console.error(`\n${failures.length} check(s) failed.\n\nServer log:\n${serverLog.slice(-2000)}`);
  process.exit(1);
}
console.log("\nUnreachable-database regression passed: routes are bounded and no unverified data is published.");
process.exit(0);
