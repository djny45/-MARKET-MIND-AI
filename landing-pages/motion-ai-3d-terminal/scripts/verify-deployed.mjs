#!/usr/bin/env node
/**
 * Verifies that a DEPLOYED URL is serving the fail-closed research build:
 * no fabricated prices, no demo-mode claims, and explicit provider-unavailable
 * states. Read-only: no deploys, no secrets.
 *
 *   node scripts/verify-deployed.mjs https://motion-ai-3d-terminal.vercel.app
 */

const base = (process.argv[2] ?? "https://motion-ai-3d-terminal.vercel.app").replace(/\/$/, "");
const failures = [];

function check(name, ok, detail = "") {
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
  if (!ok) failures.push(name);
}

async function main() {
  console.log(`Checking ${base}\n`);

  const home = await fetch(`${base}/`, { cache: "no-store" });
  const html = await home.text();
  check("homepage HTTP 200", home.status === 200, `status=${home.status}`);
  // A byte-count threshold penalizes the fail-closed build for removing
  // generated code. Assert the shell semantically instead.
  check("terminal shell is rendered", /MARKET MIND|market mind ai/i.test(html), `${html.length} bytes`);
  check("old boot fallback is GONE", !html.includes("awaiting database handshake"));
  check("unavailable state is rendered", html.includes("NO VERIFIED QUOTE"));
  const fabricatedClaims = ["simulated market data", "generated specialist agent profiles", "read-only demo mode"];
  const presentClaims = fabricatedClaims.filter((phrase) => html.toLowerCase().includes(phrase));
  check("no fabricated-data or demo-mode claims", presentClaims.length === 0, presentClaims.join(", "));

  const market = await fetch(`${base}/api/market`, { cache: "no-store" });
  const body = await market.json();
  check("market endpoint responds with an explicit provider state", [200, 503].includes(market.status), `status=${market.status}`);
  check(
    "market snapshot is provider-unavailable, not simulated",
    body.dataOrigin === "provider-unavailable" && body.unavailable === true,
    `origin=${body.dataOrigin}`,
  );
  check("market snapshot publishes no unverified records",
    Array.isArray(body.instruments) && body.instruments.length === 0
      && Array.isArray(body.signals) && body.signals.length === 0
      && body.agents?.total === 0);

  const health = await fetch(`${base}/api/health`, { cache: "no-store" });
  const hb = await health.json();
  check("health reports real DB state", ["connected", "unconfigured", "unavailable"].includes(hb.database), `database=${hb.database}`);
  check("health never claims false success", hb.ok === (hb.database === "connected"));
  check("health does not promote database connectivity to verified observations",
    hb.dataOrigin === "provider-unavailable" && hb.agents?.ready === false);
  check("health detail does not claim synthetic or demo data",
    !/(demo-synthetic|database-simulated|synthetic demo|read-only demo mode)/i.test(String(hb.detail ?? "")));

  if (failures.length) {
    console.error(`\n${failures.length} check(s) failed — deployment is STALE.`);
    console.error(
      process.env.PROMOTE_HINT ??
        "Promote the latest verified fail-closed commit of fix/terminal-no-generated-data (PR #182) in the Vercel dashboard.",
    );
    process.exit(1);
  }
  console.log("\nDeployment is serving the fixed build.");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
