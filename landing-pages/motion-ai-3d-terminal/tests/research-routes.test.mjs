import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";

import { GET as getDerivatives } from "../src/app/api/research/derivatives/route.ts";
import { GET as getDaily } from "../src/app/api/research/daily/route.ts";
import { GET as getIntelligence } from "../src/app/api/research/intelligence/route.ts";

const originalFetch = globalThis.fetch;
const originalUrl = process.env.MARKET_MIND_API_URL;
const originalToken = process.env.MARKET_MIND_API_TOKEN;

function json(body, status = 200) {
  return Response.json(body, { status });
}

describe("3D unified research proxies", () => {
  beforeEach(() => {
    process.env.MARKET_MIND_API_URL = "https://api.example.test";
    process.env.MARKET_MIND_API_TOKEN = "backend-token";
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    if (originalUrl === undefined) delete process.env.MARKET_MIND_API_URL;
    else process.env.MARKET_MIND_API_URL = originalUrl;
    if (originalToken === undefined) delete process.env.MARKET_MIND_API_TOKEN;
    else process.env.MARKET_MIND_API_TOKEN = originalToken;
  });

  it("derivatives proxy rejects invalid instruments and forwards the token", async () => {
    assert.equal(
      (await getDerivatives(new Request("http://localhost/api/research/derivatives?symbol=BAD"))).status,
      400,
    );
    let calledUrl = "";
    let authorization = "";
    globalThis.fetch = async (input, init) => {
      calledUrl = String(input);
      authorization = new Headers(init?.headers).get("authorization") ?? "";
      return json({ symbol: "ETH-USDT-SWAP", status: "historical", sources: {} });
    };
    const response = await getDerivatives(
      new Request("http://localhost/api/research/derivatives?symbol=ETH-USDT-SWAP"),
    );
    assert.equal(response.status, 200);
    assert.match(calledUrl, /\/api\/research\/derivatives\/snapshot\?/);
    assert.match(calledUrl, /symbol=ETH-USDT-SWAP/);
    assert.match(calledUrl, /include_hyperliquid=true/);
    assert.equal(authorization, "Bearer backend-token");
    const payload = await response.json();
    assert.equal(JSON.stringify(payload).includes("backend-token"), false);
  });

  it("daily proxy returns the latest archived reports with quality context", async () => {
    const calls = [];
    globalThis.fetch = async (input, init) => {
      const url = new URL(String(input));
      calls.push(url);
      assert.equal(new Headers(init?.headers).get("authorization"), "Bearer backend-token");
      if (url.pathname === "/api/daily/status") {
        return json({ latest_cycles: [{ cycle_id: "daily-2026-12-08" }] });
      }
      if (url.pathname === "/api/daily/archive") {
        return json({
          count: 1,
          rows: [{
            cycle_id: "daily-2026-12-08",
            market_group: "us",
            report: { cycle_context: { quality_scorecard: { usable_observations: 2 } } },
          }],
        });
      }
      return json({ detail: "not found" }, 404);
    };
    const response = await getDaily();
    assert.equal(response.status, 200);
    const payload = await response.json();
    assert.equal(payload.archive.count, 1);
    assert.equal(
      payload.archive.rows[0].report.cycle_context.quality_scorecard.usable_observations,
      2,
    );
    const archiveCall = calls.find((url) => url.pathname === "/api/daily/archive");
    assert.equal(archiveCall.searchParams.get("cycle_id"), "daily-2026-12-08");
    assert.equal(archiveCall.searchParams.get("include_reports"), "true");
  });

  it("wraps non-JSON upstream failures as structured unavailable JSON", async () => {
    globalThis.fetch = async () => new Response("upstream unavailable", { status: 503 });
    const response = await getDaily();
    assert.equal(response.status, 503);
    const payload = await response.json();
    assert.equal(payload.status, "unavailable");
    assert.match(payload.detail, /HTTP 503 without a JSON payload/);
  });

  it("intelligence proxy resolves existing skills and preserves partial failures", async () => {
    globalThis.fetch = async (input) => {
      const url = new URL(String(input));
      if (url.pathname === "/api/intelligence/research/topics") {
        return json({ topics: ["crypto_order_flow", "liquidations"] });
      }
      if (url.pathname === "/api/intelligence/research/skill") {
        const topic = url.searchParams.get("topic");
        return json({
          topic,
          available: true,
          skill_id: topic === "liquidations" ? "mm-skill-170" : "mm-skill-168",
          skill_title: "Existing skill",
          new_agents_created: false,
          new_skills_created: false,
        });
      }
      if (url.pathname === "/api/terminal/providers") {
        return json({ detail: "provider quality unavailable" }, 503);
      }
      if (url.pathname === "/api/integrations/status") {
        return json({
          integrations: [{
            name: "exocharts",
            label: "Exocharts",
            status: "not_configured",
            credential_configured: false,
            connection_verified: false,
            boundary: "No authorized server API established.",
          }],
        });
      }
      return json({ detail: "not found" }, 404);
    };
    const response = await getIntelligence();
    assert.equal(response.status, 200);
    const payload = await response.json();
    assert.equal(payload.skills.length, 2);
    assert.equal(payload.skills[1].skill_id, "mm-skill-170");
    assert.equal(payload.providers, null);
    assert.equal(payload.integrations.integrations[0].connection_verified, false);
    assert.deepEqual(payload.failures.map((failure) => failure.name), ["providers"]);
  });
});