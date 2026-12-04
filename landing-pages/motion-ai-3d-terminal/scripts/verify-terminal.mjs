#!/usr/bin/env node
/**
 * Verification harness for truthful terminal availability states.
 *
 * Requires a running server (next start). Use BASE_URL to point at it.
 * Tests the public HTTP surface; no credentials are read or printed.
 */

const base = process.env.BASE_URL ?? "http://127.0.0.1:3123";
const failures = [];

function check(name, condition, detail = "") {
  if (condition) console.log(`PASS  ${name}`);
  else {
    failures.push(`${name}${detail ? `: ${detail}` : ""}`);
    console.error(`FAIL  ${name}${detail ? `: ${detail}` : ""}`);
  }
}

async function json(path, init) {
  const response = await fetch(`${base}${path}`, init);
  let body = null;
  try { body = await response.json(); } catch {}
  return { status: response.status, body };
}

async function main() {
  const home = await fetch(`${base}/`);
  const html = await home.text();
  check("homepage HTTP 200", home.status === 200, `status=${home.status}`);
  check("homepage renders terminal shell", html.toLowerCase().includes("market mind"));
  check("homepage contains unavailable data state", /unavailable|no verified quote/i.test(html));
  check("homepage does not display a simulated feed", !/simulated feed|demo feed|synthetic demo/i.test(html));
  check("homepage does not claim autonomous agent activity", !/\d+\s+ONLINE\s*\//i.test(html));

  const market = await json("/api/market");
  check("market endpoint reports unavailable with 503", market.status === 503, `status=${market.status}`);
  check("market payload origin is unavailable", market.body?.dataOrigin === "unavailable");
  check("market payload contains no instruments", Array.isArray(market.body?.instruments) && market.body.instruments.length === 0);
  check("market payload contains no signals", Array.isArray(market.body?.signals) && market.body.signals.length === 0);

  const agents = await json("/api/agents?page=1&perPage=6");
  check("agents endpoint reports unavailable with 503", agents.status === 503, `status=${agents.status}`);
  check("agents payload is empty", Array.isArray(agents.body?.items) && agents.body.items.length === 0);

  const detail = await json("/api/agents/1");
  check("agent detail reports unavailable with 503", detail.status === 503, `status=${detail.status}`);

  const signals = await json("/api/signals?limit=5");
  check("signals endpoint reports unavailable with 503", signals.status === 503, `status=${signals.status}`);
  check("signals payload is empty", Array.isArray(signals.body?.signals) && signals.body.signals.length === 0);

  const scan = await json("/api/scan", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ count: 3 }),
  });
  check("scan endpoint reports unavailable with 503", scan.status === 503, `status=${scan.status}`);
  check("scan payload contains no generated signals", Array.isArray(scan.body?.signals) && scan.body.signals.length === 0);

  const research = await json("/api/research-bars");
  check("research-bars response is valid JSON", research.body !== null);
  if (research.body?.available === true) {
    check("each research bar includes provenance", research.body.bars.every((bar) =>
      typeof bar.source === "string" && bar.source.length > 0 &&
      typeof bar.timestamp === "string" && typeof bar.retrievedAt === "string"));
  } else {
    check("research bars are empty while unavailable", Array.isArray(research.body?.bars) && research.body.bars.length === 0);
  }

  const health = await json("/api/health");
  check("health reports a known database state",
    ["connected", "unconfigured", "unavailable", "schema-incomplete"].includes(health.body?.database));
  check("health does not assert success when data is unavailable",
    health.body?.ok === false || health.body?.database === "connected");

  if (failures.length) {
    console.error(`\n${failures.length} check(s) failed.`);
    process.exit(1);
  }
  console.log("\nAll terminal availability checks passed.");
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
