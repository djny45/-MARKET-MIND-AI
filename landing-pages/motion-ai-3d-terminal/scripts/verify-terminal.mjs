#!/usr/bin/env node
/** Terminal provenance verification. Requires a running Next.js server. */
import { readFile } from "node:fs/promises";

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
  // 0. Schema parity: the active app's DB schema must match the extracted
  // parity fixture (scripts/fixtures/imported-schema.ts, copied byte-for-byte
  // from the imported snapshot at extraction time). The verifier no longer
  // depends on the motion-ai-3d-terminal-import tree existing, so the
  // snapshot can be retired in a separate, deliberate change. Updating the
  // schema requires consciously updating the fixture in the same change.
  try {
    const [activeSchema, fixtureSchema] = await Promise.all([
      readFile(new URL("../src/db/schema.ts", import.meta.url), "utf8"),
      readFile(new URL("./fixtures/imported-schema.ts", import.meta.url), "utf8"),
    ]);
    check(
      "terminal DB schema matches parity fixture",
      activeSchema === fixtureSchema,
      "src/db/schema.ts differs from scripts/fixtures/imported-schema.ts; sync the fixture consciously",
    );
  } catch (error) {
    check(
      "terminal DB schema matches parity fixture",
      false,
      `unable to read a schema copy: ${error?.code ?? error}`,
    );
  }

  const home = await fetch(`${base}/`);
  const html = await home.text();
  check("homepage HTTP 200", home.status === 200, `status=${home.status}`);
  check("terminal shell renders", /AETHER|MARKET-MIND-AI|MARKET MIND|market mind ai/i.test(html));
  check("sandbox and hypothetical scenario panels are absent",
    !/SANDBOX|Research Scenario Desk|Tracked Scenarios|LOG LONG SCENARIO|LOG SHORT SCENARIO/i.test(html));
  check("market quote unavailable state renders", html.includes("NO VERIFIED INSTRUMENTS") || html.toLowerCase().includes("market data unavailable"));
  check("old generated-signal heading removed", !html.includes("Simulated Agent Signals"));
  check("old synthetic price labels removed", !/simulated model|generated bias/i.test(html));
  const fabricatedClaims = ["simulated market data", "generated specialist agent profiles", "read-only demo mode"];
  const presentClaims = fabricatedClaims.filter((phrase) => html.toLowerCase().includes(phrase));
  check("no fabricated-data or demo-mode claims in page metadata", presentClaims.length === 0, presentClaims.join(", "));

  const market = await json("/api/market");
  check("market endpoint responds with an explicit provider state", [200, 503].includes(market.status));
  check("market snapshot never claims provider observations without provenance",
    market.body?.dataOrigin === "provider-unavailable" && market.body?.unavailable === true);
  check("market snapshot publishes no unverified records",
    Array.isArray(market.body?.instruments) && market.body.instruments.length === 0 &&
    Array.isArray(market.body?.signals) && market.body.signals.length === 0 && market.body?.agents?.total === 0);

  const agents = await json("/api/agents?page=1&perPage=6");
  check("agent directory serves the template registry", agents.status === 200 && agents.body?.total === 550 && Array.isArray(agents.body?.items) && agents.body.items.length === 6);
  check("agent templates carry no invented performance",
    Array.isArray(agents.body?.items) && agents.body.items.every((item) => item.status === "template" && item.accuracy === null && item.pnl === null));
  const detail = await json("/api/agents/worker_001");
  check("agent detail resolves template callsign", detail.status === 200 && detail.body?.codename === "Trend Analyst 001" && detail.body?.status === "template");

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

  const five = await json("/api/five-market");
  check("five-market endpoint responds without inventing data", [200, 503].includes(five.status));
  if (five.status === 200) {
    const markets = Array.isArray(five.body?.markets) ? five.body.markets : [];
    const quotes = markets.flatMap((market) => Array.isArray(market.quotes) ? market.quotes : []);
    const hasProvenance = (quote) => {
      const status = typeof quote.status === "string" ? quote.status.toUpperCase() : "";
      return ["LIVE", "DELAYED", "HISTORICAL"].includes(status)
        && typeof quote.source === "string" && Boolean(quote.source.trim())
        && Number.isFinite(Date.parse(quote.timestamp))
        && Number.isFinite(Date.parse(quote.retrieved_at))
        && Date.parse(quote.retrieved_at) >= Date.parse(quote.timestamp)
        && typeof quote.last === "number" && Number.isFinite(quote.last) && quote.last > 0
        && quote.stale !== true;
    };
    const usable = quotes.filter(hasProvenance).length;
    check("five-market totals match validated quotes",
      five.body?.totals?.usable === usable && five.body?.totals?.unavailable === quotes.length - usable,
      `totals=${JSON.stringify(five.body?.totals)} usable=${usable}`);
    check("five-market never reports usable quotes from an unavailable board",
      markets.every((market) => {
        const rows = Array.isArray(market.quotes) ? market.quotes : [];
        return rows.some(hasProvenance) || !["fresh", "LIVE", "DELAYED", "HISTORICAL"].includes(market.market_status);
      }));
  }

  const health = await json("/api/health");
  check("health responds", health.status === 200 || health.status === 503);
  if (typeof health.body?.detail === "string") {
    check("health detail does not expose credentials", !/(password|postgres:\/\/|@[0-9]+\.[0-9]+\.[0-9]+)/i.test(health.body.detail));
    check("health detail does not claim synthetic or demo data", !/(demo-synthetic|database-simulated|synthetic demo|read-only demo mode)/i.test(health.body.detail));
  }
  check("health does not promote database connectivity to verified observations",
    health.body?.dataOrigin === "provider-unavailable" && health.body?.agents?.ready === false);
  const backend = await json("/api/backend");
  check("optional backend probe responds", backend.status === 200);
  check("backend status is explicit", ["disabled", "connected", "direct", "unavailable", "authentication_required"].includes(backend.body?.status));
  check("backend never claims local simulation", backend.body?.dataOrigin !== "local-simulation");

  if (failures.length) { console.error(`\n${failures.length} check(s) failed.`); process.exit(1); }
  console.log("\nAll terminal provenance checks passed.");
}
main().catch(error => { console.error(error); process.exit(1); });
