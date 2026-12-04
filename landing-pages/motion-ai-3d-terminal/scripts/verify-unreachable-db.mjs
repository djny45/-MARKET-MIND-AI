#!/usr/bin/env node
/**
 * Regression: an unreachable DATABASE_URL must never leave any browser-facing
 * endpoint waiting forever. Starts a local production server against a
 * black-holed address and asserts every route settles within a bound and
 * fails closed with an explicit unavailable state and never manufactures data.
 *
 *   node scripts/verify-unreachable-db.mjs
 *
 * No credentials are read, printed or written to any database. The address
 * below is RFC 5737 TEST-NET space, guaranteed non-routable.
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
    try {
      const r = await fetch(`${BASE}/icon.svg`, { signal: AbortSignal.timeout(1000) });
      if (r.ok) return;
    } catch {
      // not ready yet
    }
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  throw new Error("server did not start");
}

async function timed(path, init) {
  const started = Date.now();
  const response = await fetch(`${BASE}${path}`, {
    ...init,
    signal: AbortSignal.timeout(DEADLINE_MS),
    cache: "no-store",
  });
  const text = await response.text();
  return { status: response.status, ms: Date.now() - started, text };
}

function parseJson(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

const child = spawn("npm", ["run", "start", "--", "-p", String(PORT)], {
  env: { ...process.env, DATABASE_URL, DATABASE_TIMEOUT_MS: "3000" },
  stdio: ["ignore", "pipe", "pipe"],
  detached: true,
});
let serverLog = "";
child.stdout.on("data", (chunk) => { serverLog += chunk.toString(); });
child.stderr.on("data", (chunk) => { serverLog += chunk.toString(); });

// Every browser-facing data route must be bounded and labelled.
const routes = [
  { path: "/", kind: "html" },
  { path: "/api/market", kind: "json" },
  { path: "/api/health", kind: "health" },
  { path: "/api/agents", kind: "json" },
  { path: "/api/agents/1", kind: "json" },
  { path: "/api/signals", kind: "json" },
  {
    path: "/api/scan",
    kind: "json",
    init: {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ count: 3 }),
    },
  },
];

try {
  await waitForServer();

  for (const route of routes) {
    try {
      const result = await timed(route.path, route.init);
      check(`${route.path} responds within ${DEADLINE_MS}ms`, result.ms < DEADLINE_MS, `${result.ms}ms status=${result.status}`);

      if (route.kind === "html") {
        check(`${route.path} discloses unavailable verified data`, /verified data|provider observations|unavailable/i.test(result.text));
        check(`${route.path} has no boot screen`, !result.text.includes("awaiting database handshake"));
        check(`${route.path} makes no demo-data claim`, !/demo-synthetic|simulated online states|generated profiles/i.test(result.text));
      } else if (route.kind === "health") {
        const body = parseJson(result.text);
        check("health reports an unconfigured or unavailable database", ["unavailable", "unconfigured"].includes(body?.database), `database=${body?.database}`);
        check("health never claims ok", body?.ok === false);
      } else {
        const body = parseJson(result.text);
        const expectedStatus = route.path === "/api/scan" ? 409 : 503;
        check(`${route.path} fails closed without provider data`, result.status === expectedStatus, `status=${result.status}`);
        check(`${route.path} labels data origin unavailable`, body?.dataOrigin === "unavailable", `origin=${body?.dataOrigin}`);
        check(`${route.path} exposes no generated records`, !Array.isArray(body?.agents) || body.agents.length === 0);
        check(`${route.path} exposes no synthetic signals`, !Array.isArray(body?.signals) || body.signals.length === 0);
      }
    } catch (error) {
      check(`${route.path} responds within ${DEADLINE_MS}ms`, false, error instanceof Error ? error.message : String(error));
    }
  }
} finally {
  // Kill the whole process group: next spawns a next-server child that would
  // otherwise keep stdio open and prevent this harness from exiting.
  try {
    process.kill(-child.pid, "SIGTERM");
  } catch {
    child.kill("SIGTERM");
  }
  child.stdout.destroy();
  child.stderr.destroy();
}

if (failures.length) {
  console.error(`\n${failures.length} check(s) failed.\n\nServer log:\n${serverLog.slice(-2000)}`);
  process.exit(1);
}
console.log("\nUnreachable-database regression passed: endpoints are bounded and fail closed without synthetic data.");
process.exit(0);
