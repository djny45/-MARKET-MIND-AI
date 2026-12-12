/**
 * Regression tests for the read-only MARKET-MIND-AI backend adapter.
 *
 * The integration pills must never turn credential presence into a claim of a
 * verified connection, and no secret value may ever reach the browser snapshot.
 * Run with: npm test (Node >= 22.18 type-stripping).
 */
import test from "node:test";
import assert from "node:assert/strict";

process.env.MARKET_MIND_API_URL = "http://backend.test";
process.env.MARKET_MIND_API_TIMEOUT_MS = "2000";

const adapter = await import("../src/lib/marketMindAdapter.ts");

function response(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

function withFetch(handler) {
  const original = globalThis.fetch;
  globalThis.fetch = handler;
  return () => {
    globalThis.fetch = original;
  };
}

function backendPayloads(overrides = {}) {
  return {
    "/api/health": { status: "ok" },
    "/api/workers": { count: 3 },
    "/api/providers/status": { live_providers: ["yahoo-us-equities"] },
    "/api/integrations/status": {
      status: "ok",
      mode: "credential_presence_only",
      integrations: [
        {
          name: "exocharts",
          label: "Exocharts",
          status: "configured",
          credential_configured: true,
          connection_verified: false,
          env_vars: ["EXOCHART_API_KEY"],
          purpose: "Optional reference workspace.",
          boundary: "Credential presence only.",
        },
        {
          name: "marketlab",
          label: "Market Lab",
          status: "not_configured",
          credential_configured: false,
          connection_verified: false,
          env_vars: ["MARKETLAB_API_KEY"],
          purpose: "Optional market-data access.",
          boundary: "No entitlement implied.",
        },
        { bogus: true },
      ],
    },
    ...overrides,
  };
}

test("maps credential presence without claiming a verified connection", async () => {
  const payloads = backendPayloads();
  const restore = withFetch(async (url) =>
    response(payloads[new URL(url).pathname]),
  );
  try {
    const snapshot = await adapter.probeMarketMindBackend();
    assert.equal(snapshot.status, "connected");
    assert.equal(snapshot.dataOrigin, "market-mind-backend");
    assert.equal(snapshot.workers, 3);
    assert.equal(snapshot.integrations.length, 2, "malformed rows are dropped");

    const exocharts = snapshot.integrations.find((item) => item.name === "exocharts");
    assert.equal(exocharts.status, "configured");
    assert.equal(exocharts.credential_configured, true);
    assert.equal(exocharts.connection_verified, false);
    assert.deepEqual(exocharts.env_vars, ["EXOCHART_API_KEY"]);

    const marketlab = snapshot.integrations.find((item) => item.name === "marketlab");
    assert.equal(marketlab.status, "not_configured");
    assert.equal(marketlab.credential_configured, false);

    const serialized = JSON.stringify(snapshot);
    assert.ok(!serialized.includes("secret-value"), "no secret value is serialized");
    assert.ok(snapshot.integrations.every((item) => item.name && item.label));
  } finally {
    restore();
  }
});

test("an unavailable integration endpoint hides pills without failing the probe", async () => {
  const payloads = backendPayloads();
  const restore = withFetch(async (url) => {
    const path = new URL(url).pathname;
    if (path === "/api/integrations/status") return response({ detail: "down" }, 503);
    return response(payloads[path]);
  });
  try {
    const snapshot = await adapter.probeMarketMindBackend();
    assert.equal(snapshot.status, "connected");
    assert.deepEqual(snapshot.integrations, []);
  } finally {
    restore();
  }
});

test("an unhealthy backend with unreachable direct providers never reports connected", async () => {
  const payloads = backendPayloads({ "/api/health": { status: "degraded" } });
  const restore = withFetch(async (url) => {
    if (String(url).includes("data-api.binance.vision")) return response({}, 503);
    return response(payloads[new URL(url).pathname]);
  });
  try {
    const snapshot = await adapter.probeMarketMindBackend();
    assert.equal(snapshot.status, "unavailable");
    assert.equal(snapshot.dataOrigin, "provider-unavailable");
    assert.equal(snapshot.integrations, undefined);
  } finally {
    restore();
  }
});

test("unhealthy backend falls back to direct-provider status when public bridge is reachable", async () => {
  const payloads = backendPayloads({ "/api/health": { ok: true, service: "legacy-worker" } });
  const restore = withFetch(async (url) => {
    if (String(url).includes("data-api.binance.vision")) return response({});
    return response(payloads[new URL(url).pathname]);
  });
  try {
    const snapshot = await adapter.probeMarketMindBackend();
    assert.equal(snapshot.status, "direct");
    assert.equal(snapshot.dataOrigin, "direct-public-providers");
    assert.equal(snapshot.detail, "backend_unhealthy");
  } finally {
    restore();
  }
});

test("authentication failures are surfaced without inventing data", async () => {
  const restore = withFetch(async () => response({ detail: "login" }, 401));
  try {
    const snapshot = await adapter.probeMarketMindBackend();
    assert.equal(snapshot.status, "authentication_required");
    assert.equal(snapshot.dataOrigin, "provider-unavailable");
  } finally {
    restore();
  }
});
