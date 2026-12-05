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

import { readFile } from "node:fs/promises";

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
  // 0. Schema parity: the imported snapshot's copy of the terminal DB schema
  // must not diverge silently from the active app's copy.
  try {
    const [activeSchema, importedSchema] = await Promise.all([
      readFile(new URL("../src/db/schema.ts", import.meta.url), "utf8"),
      readFile(new URL("../../motion-ai-3d-terminal-import/src/db/schema.ts", import.meta.url), "utf8"),
    ]);
    check(
      "terminal DB schema matches imported snapshot",
      activeSchema === importedSchema,
      "src/db/schema.ts differs from the motion-ai-3d-terminal-import copy; sync the copies consciously",
    );
  } catch (error) {
    check(
      "terminal DB schema matches imported snapshot",
      false,
      `unable to read a schema copy: ${error?.code ?? error}`,
    );
  }

  // 1. Homepage must render with real content, not the blank boot fallback.
  const home = await fetch(`${base}/`);
  const html = await home.text();
  check("homepage HTTP 200", home.status === 200, `status=${home.status}`);
  check("homepage renders terminal shell", html.includes("terminal") || html.includes("market mind ai"));
  check("homepage has no boot-only fallback", !html.includes("awaiting database handshake"));

  // 2. Market snapshot: demo origin must be explicit when DB is unavailable.
  const market = await json("/api/market");
  check("market endpoint HTTP 200", market.status === 200, `status=${market.status}`);
  const origin = market.body?.dataOrigin;
  check(
    "market data origin is explicit",
    origin === "demo-synthetic" || origin === "database-simulated",
    `origin=${origin}`,
  );
  check("market snapshot has instruments", Array.isArray(market.body?.instruments) && market.body.instruments.length > 0);
  check("market snapshot has 550 agents", market.body?.agents?.total === 550, `total=${market.body?.agents?.total}`);
  check("market snapshot has signals", Array.isArray(market.body?.signals) && market.body.signals.length > 0);
  const markets = new Set((market.body?.instruments ?? []).map((item) => item.market));
  const requiredMarkets = ["gold", "silver", "crude", "forex", "us", "india", "crypto"];
  check("all seven markets present", requiredMarkets.every((m) => markets.has(m)), `markets=${[...markets].join(",")}`);
  check("crypto research panel is present", markets.has("crypto"), `markets=${[...markets].join(",")}`);
  check("crypto instruments are synthetic-labelled", (market.body?.instruments ?? [])
    .filter((item) => item.market === "crypto")
    .every((item) => /synthetic/i.test(item.name)), "crypto instrument names lack synthetic label");
  check("crypto session is continuous research panel", (market.body?.sessions ?? [])
    .some((session) => session.market === "crypto" && session.status === "open" && session.label === "24/7"), "no 24/7 crypto session");
  if (origin === "demo-synthetic") {
    check("demo mode is flagged in API", market.body?.demo === true, `demo=${market.body?.demo}`);
    check("demo banner is rendered", html.includes("read-only demo mode"));
    // Honesty: in demo mode no control may claim a real swarm deployment,
    // and generated profiles must not be presented as live-running agents.
    check("no false swarm-deploy control in demo mode", !html.includes("deploy swarm"), "found literal 'deploy swarm'");
    check("scan controls labelled as simulated", html.includes("simulate swarm") && html.includes("simulate scan"), "missing simulate labels");
    check("agent lattice labelled as generated profiles", html.includes("generated profiles"), "missing generated-profile disclosure");
    const visibleText = html.replace(/&amp;/g, "&").toLowerCase();
    check("no false 'live nodes' claim", !visibleText.includes("live nodes"), "found literal 'live nodes'");
    check("no false 'agents online' claim", !visibleText.includes("agents online"), "found literal 'agents online'");
    check("no false 'live signals' claim", !visibleText.includes("live signals"), "found literal 'live signals'");
    check("no false 'live agent signals' claim", !visibleText.includes("live agent signals"), "found literal 'live agent signals'");
    check(
      "generated telemetry is disclosed",
      visibleText.includes("generated agent profiles") && visibleText.includes("generated research signals"),
      "missing generated-telemetry disclosure",
    );
    check(
      "generated agent performance is disclosed",
      visibleText.includes("generated accuracy")
        && visibleText.includes("generated avg acc")
        && visibleText.includes("generated p&l"),
      "missing generated agent metric disclosure",
    );
    check("no unqualified net P&L claim", !visibleText.includes("net p&l"), "found unqualified net P&L");
    const confidences = (market.body?.signals ?? []).map((signal) => signal.confidence);
    check(
      "signal confidence uses the percent contract (UI renders N%)",
      confidences.length > 0 && confidences.every((value) => typeof value === "number" && value >= 50 && value <= 100),
      `sample=${confidences.slice(0, 3).join(",")}`,
    );
  }

  // Optional research bars: disabled by default, never live/execution-grade.
  const research = await json("/api/research-bars");
  check("research-bars endpoint HTTP 200", research.status === 200, `status=${research.status}`);
  check("research-bars declares provenance", research.body?.dataOrigin === "binance-public-research", `origin=${research.body?.dataOrigin}`);
  if (research.body?.enabled === false) {
    check("research bars disabled without opt-in env", research.body.available === false && research.body.bars.length === 0);
  } else {
    check("research bars carry source and timestamps", research.body.bars.every((b) => b.source === "binance-public" && b.status === "live" && b.retrievedAt && b.timestamp));
    check("research bars report freshness and stale flag", typeof research.body.freshnessMinutes === "number" && typeof research.body.stale === "boolean");
  }

  // 3. Health must never falsely claim a connection.
  const health = await json("/api/health");
  check(
    "health reports known database state",
    ["connected", "unconfigured", "unavailable", "schema-incomplete"].includes(health.body?.database),
    `database=${health.body?.database}`,
  );
  check(
    "health separates agent-grid readiness from database",
    health.body?.agents && typeof health.body.agents.ready === "boolean" && typeof health.body.agents.source === "string",
  );
  if (health.body?.database === "connected") {
    check("connected health reports no demo mode", health.body.demoMode === false);
    check("connected health reports agent count", typeof health.body.agents.count === "number", `count=${health.body.agents.count}`);
    check(
      "agent-grid readiness matches agent count",
      health.body.agents.ready === ((health.body.agents.count ?? 0) > 0),
      `ready=${health.body.agents.ready} count=${health.body.agents.count}`,
    );
  } else {
    check("unconfigured/unavailable health is 503", health.status === 503, `status=${health.status}`);
    check("health reports demo mode", health.body?.demoMode === true);
    check("health includes remediation", typeof health.body?.remediation === "string");
    check("health does not claim ok", health.body?.ok === false);
  }
  if (typeof health.body?.detail === "string") {
    check("health detail exposes no credentials", !/(password|postgres:\/\/|@[0-9]+\.[0-9]+\.[0-9]+)/i.test(health.body.detail));
  }
  if (market.body?.demoReason) {
    check("demo reason exposes no credentials", !/(password|postgres:\/\/|@[0-9]+\.[0-9]+\.[0-9]+)/i.test(market.body.demoReason));
  }

  // 4. Other API contracts stay usable in demo mode.
  const agents = await json("/api/agents?page=1&perPage=6");
  check("agents endpoint HTTP 200", agents.status === 200);
  check("agents payload labels origin", !!agents.body?.dataOrigin);
  check("agents payload has items", Array.isArray(agents.body?.items) && agents.body.items.length > 0);

  const detail = await json("/api/agents/1");
  check("agent detail HTTP 200", detail.status === 200);
  check("agent detail labels origin", !!detail.body?.dataOrigin);

  const signals = await json("/api/signals?limit=5");
  check("signals endpoint HTTP 200", signals.status === 200);
  check("signals payload labels origin", !!signals.body?.dataOrigin);

  const scan = await json("/api/scan", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ count: 3 }),
  });
  check("scan endpoint HTTP 200", scan.status === 200);
  check("scan payload labels origin", !!scan.body?.dataOrigin);

  // 5. Optional backend probe must remain informational (never an error).
  const backend = await json("/api/backend");
  check("backend probe HTTP 200", backend.status === 200);
  check(
    "backend probe reports a valid status (backend unavailable is allowed)",
    ["disabled", "connected", "unavailable", "authentication_required"].includes(backend.body?.status),
    `status=${backend.body?.status}`,
  );

  // 6. Honest counts: online agents are a subset of generated profiles.
  const stats = market.body?.agents ?? {};
  const online = (stats.active ?? 0) + (stats.scanning ?? 0) + (stats.debating ?? 0);
  check("online count is reported separately from profile total", online > 0 && online <= (stats.total ?? 0), `online=${online}/${stats.total}`);
  check("UI labels profiles, not autonomous agents", html.includes("PROFILES") || html.includes("profiles"));

  // 7. Refresh/recovery: each poll payload must carry enough state for the
  // client to re-derive its demo banner (TerminalShell sets demoReason from
  // dataOrigin), otherwise a DB state change would leave a stale label.
  check("snapshot carries dataOrigin for live demo-state sync", origin === "database-simulated" || origin === "demo-synthetic");
  check(
    "demo flag is consistent with data origin",
    origin === "demo-synthetic" ? market.body?.demo === true : market.body?.demo !== true,
    `origin=${origin} demo=${market.body?.demo}`,
  );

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
