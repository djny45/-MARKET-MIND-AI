#!/usr/bin/env node
/** Terminal provenance verification. Requires a running Next.js server. */
const base = process.env.BASE_URL ?? "http://127.0.0.1:3123";
const failures = [];
function check(name, condition, detail = "") {
  if (condition) console.log(`PASS  ${name}`);
  else { failures.push(`${name}${detail ? `: ${detail}` : ""}`); console.error(`FAIL  ${name}${detail ? `: ${detail}` : ""}`); }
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
  check("terminal shell renders", /MARKET MIND|market mind ai/i.test(html));
  check("market quote unavailable state renders", html.includes("NO VERIFIED QUOTE"));
  check("old generated-signal heading removed", !html.includes("Simulated Agent Signals"));
  check("old synthetic price labels removed", !/simulated model|generated bias/i.test(html));

  const market = await json("/api/market");
  check("market endpoint responds with an explicit provider state", [200, 503].includes(market.status));
  check("market snapshot never claims provider observations without provenance",
    market.body?.dataOrigin === "provider-unavailable" && market.body?.unavailable === true);
  check("market snapshot publishes no unverified records",
    Array.isArray(market.body?.instruments) && market.body.instruments.length === 0 &&
    Array.isArray(market.body?.signals) && market.body.signals.length === 0 && market.body?.agents?.total === 0);

  const agents = await json("/api/agents?page=1&perPage=6");
  check("agent directory unavailable until records are verified", [200, 503].includes(agents.status) && agents.body?.unavailable === true);
  check("agent directory returns empty rows", Array.isArray(agents.body?.items) && agents.body.items.length === 0);
  const detail = await json("/api/agents/1");
  check("agent detail unavailable until records are verified", [404, 503].includes(detail.status));

  const signals = await json("/api/signals?limit=5");
  check("signal endpoint unavailable until records are verified", [200, 503].includes(signals.status) && signals.body?.unavailable === true);
  check("signal endpoint returns no rows", Array.isArray(signals.body?.signals) && signals.body.signals.length === 0);
  const scan = await json("/api/scan", { method: "POST" });
  check("scan cannot create records before provider ingestion", [200, 503].includes(scan.status) && scan.body?.unavailable === true);
  check("scan endpoint returns no signals", Array.isArray(scan.body?.signals) && scan.body.signals.length === 0);

  const bars = await json("/api/research-bars");
  check("research-bars endpoint responds", [200, 503].includes(bars.status));
  if (bars.status === 200 && bars.body?.enabled === false) {
    check("disabled bars return no data", bars.body.available === false && Array.isArray(bars.body.bars) && bars.body.bars.length === 0);
  } else if (bars.status === 200) {
    check("bars contain source and event/retrieval timestamps", Array.isArray(bars.body?.bars) && bars.body.bars.every(b => b.source && b.timestamp && b.retrievedAt));
  }

  const health = await json("/api/health");
  check("health responds", health.status === 200 || health.status === 503);
  if (typeof health.body?.detail === "string") check("health detail does not expose credentials", !/(password|postgres:\/\/|@[0-9]+\.[0-9]+\.[0-9]+)/i.test(health.body.detail));
  const backend = await json("/api/backend");
  check("optional backend probe responds", backend.status === 200);
  check("backend status is explicit", ["disabled", "connected", "unavailable", "authentication_required"].includes(backend.body?.status));

  if (failures.length) { console.error(`\n${failures.length} check(s) failed.`); process.exit(1); }
  console.log("\nAll terminal provenance checks passed.");
}
main().catch(error => { console.error(error); process.exit(1); });
