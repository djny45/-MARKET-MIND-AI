/**
 * Regression tests: derived live agent runtime.
 *
 * Every derived agent view must be a pure function of verified quotes and
 * actually-observed session signals: no fabricated accuracy, P&L, latency
 * or signal counts. Run with: npm test (Node >= 22.18 type-stripping).
 */
import test from "node:test";
import assert from "node:assert/strict";

const { deriveAgentViews, deriveThresholdCrosses, sessionSignalIncrements, focusQuotes } =
  await import("../src/lib/agentRuntime.ts");
const { listTemplateWorkers, workerToAgentView } = await import("../src/lib/agentRegistry.ts");

const templates = listTemplateWorkers().map(workerToAgentView);

function agentWithFocus(focus) {
  return templates.find((a) => a.focus === focus);
}

/** Monday 2026-01-05 02:00 UTC: US + India sessions closed, crypto open. */
const NOW = Date.UTC(2026, 0, 5, 2, 0, 0);

function verifiedQuote(overrides = {}) {
  return {
    symbol: "BTCUSD",
    name: "Bitcoin",
    market_group: "crypto",
    currency: "USD",
    last: 42000,
    price: 42000,
    change_pct: 0.4,
    timestamp: new Date(NOW - 5_000).toISOString(),
    retrieved_at: new Date(NOW - 5_000).toISOString(),
    status: "LIVE",
    source: "provider-a",
    ...overrides,
  };
}

function derive(quotes, { now = NOW, sessionSignals = new Map() } = {}) {
  return deriveAgentViews(templates, quotes, now, sessionSignals);
}

test("derives a view for all 550 templates with honest provenance", () => {
  const views = derive([verifiedQuote()]);
  assert.equal(views.length, 550);
  for (const view of views) {
    assert.equal(view.provenance, "derived: verified quotes");
    assert.equal(view.accuracy, null);
    assert.equal(view.pnl, null);
    assert.equal(view.status !== "template", true);
  }
});

test("active: verified focus quote retrieved within 30s", () => {
  const views = derive([verifiedQuote({ retrieved_at: new Date(NOW - 10_000).toISOString(), timestamp: new Date(NOW - 10_000).toISOString() })]);
  const cryptoAgent = views.find((v) => v.id === agentWithFocus("crypto").id);
  assert.equal(cryptoAgent.status, "active");
  assert.equal(cryptoAgent.latencyMs, 10_000);
});

test("debating: verified focus quote moved >= 1.0%", () => {
  const views = derive([verifiedQuote({ change_pct: 1.7, retrieved_at: new Date(NOW - 10_000).toISOString(), timestamp: new Date(NOW - 10_000).toISOString() })]);
  const cryptoAgent = views.find((v) => v.id === agentWithFocus("crypto").id);
  assert.equal(cryptoAgent.status, "debating");
  // Macro agents bind all verified quotes, so they debate too.
  const macroAgent = views.find((v) => v.id === agentWithFocus("macro").id);
  assert.equal(macroAgent.status, "debating");
});

test("scanning: feed connected, session open, but no recent tick", () => {
  const views = derive([verifiedQuote({ retrieved_at: new Date(NOW - 120_000).toISOString(), timestamp: new Date(NOW - 120_000).toISOString() })]);
  const cryptoAgent = views.find((v) => v.id === agentWithFocus("crypto").id);
  assert.equal(cryptoAgent.status, "scanning");
  assert.equal(cryptoAgent.latencyMs, 120_000);
});

test("idle: focus market session closed (US equities at 02:00 UTC)", () => {
  const usQuote = verifiedQuote({
    symbol: "NVDA",
    market_group: "us",
    change_pct: 0.2,
    retrieved_at: new Date(NOW - 120_000).toISOString(),
    timestamp: new Date(NOW - 120_000).toISOString(),
  });
  const views = derive([usQuote]);
  const usAgent = views.find((v) => v.id === agentWithFocus("us").id);
  assert.equal(usAgent.status, "idle");
  assert.equal(usAgent.latencyMs, 120_000);
});

test("risk-hold: all focus quotes unavailable", () => {
  const unavailable = {
    ...verifiedQuote(),
    status: "UNAVAILABLE",
    source: null,
    last: null,
    price: null,
    change_pct: null,
    stale: true,
  };
  const views = derive([unavailable]);
  const cryptoAgent = views.find((v) => v.id === agentWithFocus("crypto").id);
  assert.equal(cryptoAgent.status, "risk-hold");
  assert.equal(cryptoAgent.latencyMs, null);
});

test("latency is clamped to [0, 600000]", () => {
  const stale = derive([verifiedQuote({ retrieved_at: new Date(NOW - 900_000).toISOString(), timestamp: new Date(NOW - 900_000).toISOString() })]);
  const cryptoAgent = stale.find((v) => v.id === agentWithFocus("crypto").id);
  assert.equal(cryptoAgent.latencyMs, 600_000);

  // Clock skew: retrieved_at in the future clamps to 0, never negative.
  const skew = derive([verifiedQuote({ retrieved_at: new Date(NOW + 45_000).toISOString(), timestamp: new Date(NOW).toISOString() })], { now: NOW });
  const skewed = skew.find((v) => v.id === agentWithFocus("crypto").id);
  assert.equal(skewed.latencyMs, 0);
});

test("signalsCount comes only from observed session signals", () => {
  const empty = derive([verifiedQuote()]);
  assert.equal(empty.every((v) => v.signalsCount === 0), true);

  const cryptoAgent = agentWithFocus("crypto");
  const seeded = derive([verifiedQuote()], { sessionSignals: new Map([[cryptoAgent.id, 3]]) });
  assert.equal(seeded.find((v) => v.id === cryptoAgent.id).signalsCount, 3);
  // Other agents are never given invented counts.
  assert.equal(seeded.every((v) => v.id === cryptoAgent.id || v.signalsCount === 0), true);
});

test("gold focus binds only the XAUUSD commodities quote", () => {
  const gold = verifiedQuote({ symbol: "XAUUSD", market_group: "commodities" });
  const silver = verifiedQuote({ symbol: "XAGUSD", market_group: "commodities" });
  const bound = focusQuotes("gold", [gold, silver]);
  assert.equal(bound.length, 1);
  assert.equal(bound[0].symbol, "XAUUSD");
  const views = derive([silver]);
  const goldAgent = views.find((v) => v.id === agentWithFocus("gold").id);
  assert.equal(goldAgent.status, "risk-hold");
});

test("threshold crosses increment bound agents once per crossing", () => {
  const before = [verifiedQuote({ change_pct: 0.8 })];
  const afterUp = [verifiedQuote({ change_pct: 1.2 })];
  const crosses = deriveThresholdCrosses(before, afterUp);
  assert.ok(crosses.has("crypto") && crosses.has("macro"));
  const increments = sessionSignalIncrements(templates, crosses);
  const cryptoAgent = agentWithFocus("crypto");
  assert.equal(increments.get(cryptoAgent.id), 1);

  // No cross when the threshold is not crossed.
  const flat = deriveThresholdCrosses(before, [verifiedQuote({ change_pct: 0.9 })]);
  assert.equal(flat.size, 0);
  // No cross when the previous observation is unknown (first tick).
  const first = deriveThresholdCrosses([], afterUp);
  assert.equal(first.size, 0);
  // Crossing back down also counts.
  const backDown = deriveThresholdCrosses(afterUp, before);
  assert.ok(backDown.has("crypto"));
  // Crossing the -1.0 boundary counts.
  const down = deriveThresholdCrosses([verifiedQuote({ change_pct: -0.9 })], [verifiedQuote({ change_pct: -1.1 })]);
  assert.ok(down.has("crypto"));
});
