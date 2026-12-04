#!/usr/bin/env node
/**
 * Verification harness for the terminal's database-ready / demo fallback.
 *
 * Requires a running server (next start). Use BASE_URL to point at it.
 * Tests the real HTTP surface; no credentials are read or printed.
 *
 *   npm run start -- -p 3123 &
 *   node scripts/verify-terminal.mjs
 */

const base = process.env.BASE_URL ?? "http://127.0.0.1:3123";
const failures = [];

function check(name, condition, detail = "") {
  if (condition) {
    console.log(`PASS  ${name}`);
  } else {
    failures.push(`${name}${detail ? `: ${detail}` : ""}`);
    console.error(`FAIL  ${name}${detail ? `: ${detail}` : ""}`);
  }
}

async function json(path, init) {
  const response = await fetch(`${base}${path}`, init);
  let body;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  return { status: response.status, body };
}

async function main() {
  // 1. Homepage must render with real content, not the blank boot fallback.
  const home = await fetch(`${base}/`);
  const html = await home.text();
  check("homepage HTTP 200", home.status === 200, `status=${home.status}`);
  check("homepage renders terminal shell", html.includes("terminal") || html.includes("market mind ai"));
  check("homepage has no boot-only fallback", !html.includes("awaiting database handshake"));

  // 2. Provider gate: no market or agent values may be fabricated.
  const market = await json("/api/market");
  check("market endpoint fails closed without provider data", market.status === 503, `status=${market.status}`);
  check("market response labels origin unavailable", market.body?.dataOrigin === "unavailable");
  check("market response has no instruments", Array.isArray(market.body?.instruments) && market.body.instruments.length === 0);
  check("market response has no synthetic signals", Array.isArray(market.body?.signals) && market.body.signals.length === 0);
  check("homepage discloses missing verified data", html.includes("NO VERIFIED MARKET DATA") || html.includes("market data unavailable"));
  check("homepage does not claim live agents", !/agents online|live nodes|simulated online states/i.test(html));

  // Optional research bars: disabled by default, never live/execution-grade.
  const research = await json("/api/research-bars");
  check("research-bars endpoint HTTP 200", research.status === 200, `status=${research.status}`);
  check("research-bars declares provenance", ["binance-public-research", "backend-historical-research"].includes(research.body?.dataOrigin), `origin=${research.body?.dataOrigin}`);
  if (research.body?.enabled === false) {
    check("research bars disabled without opt-in env", research.body.available === false && research.body.bars.length === 0);
  } else {
    check("research bars carry source and timestamps", research.body.bars.every((b) => b.source === "binance-public" && b.status === "live" && b.retrievedAt && b.timestamp));
    check("research bars report freshness and stale flag", typeof research.body.freshnessMinutes === "number" && typeof research.body.stale === "boolean");
  }

  // 3. Health reports missing provider/database configuration honestly.
  const health = await json("/api/health");
  check("health is unavailable until production data is configured", health.status === 503);
  check("health does not label unavailable state as demo", health.body?.demoMode === false);
  check("health origin is unavailable", health.body?.dataOrigin === "unavailable");
  check("health does not claim database or agents ready", health.body?.ok === false && health.body?.agents?.ready === false);
  check("health includes remediation", typeof health.body?.remediation === "string");

  // 4. Synthetic profile, signal and scan routes must fail closed.
  const agents = await json("/api/agents?page=1&perPage=6");
  check("agents endpoint is unavailable without verified telemetry", agents.status === 503);
  check("agents payload has no generated items", Array.isArray(agents.body?.items) && agents.body.items.length === 0);

  const detail = await json("/api/agents/1");
  check("agent detail is unavailable without verified telemetry", detail.status === 503);

  const signals = await json("/api/signals?limit=5");
  check("signals endpoint is unavailable without provider data", signals.status === 503);
  check("signals payload is empty", Array.isArray(signals.body?.signals) && signals.body.signals.length === 0);

  const scan = await json("/api/scan", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ count: 3 }),
  });
  check("synthetic scan endpoint is disabled", scan.status === 409);
  check("scan returns no generated signals", Array.isArray(scan.body?.signals) && scan.body.signals.length === 0);

  // 5. Optional backend probe must remain informational (never an error).
  const backend = await json("/api/backend");
  check("backend probe HTTP 200", backend.status === 200);
  check(
    "backend probe reports a valid status (backend unavailable is allowed)",
    ["disabled", "connected", "unavailable", "authentication_required"].includes(backend.body?.status),
    `status=${backend.body?.status}`,
  );

  // 6. No fake counts or generated agent state may be surfaced.
  check("snapshot has no simulated activity metrics", !/generated profiles|simulated online states|signals logged|550\s+(?:agents|profiles)/i.test(html));
  check("agent activity is explicitly disabled", html.includes("AUTONOMOUS EXECUTION DISABLED") || html.includes("Agent activity disabled"));

  if (failures.length > 0) {
    console.error(`\n${failures.length} check(s) failed.`);
    process.exit(1);
  }
  console.log("\nAll terminal checks passed.");
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
