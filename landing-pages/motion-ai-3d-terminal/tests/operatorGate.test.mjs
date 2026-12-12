/**
 * Regression tests: refresh (provider ingestion) must fail closed.
 *
 * The research-bars proxy POSTs to backend ingestion with the server-side
 * MARKET_MIND_API_TOKEN when refresh=true. Without an operator token
 * configured, or without a matching header, refresh must be denied so
 * unauthenticated callers cannot trigger ingestion through our credential.
 * Run with: npm test (Node >= 22.18 type-stripping).
 */
import test from "node:test";
import assert from "node:assert/strict";

const { refreshAuthorized, operatorAuthorized, OPERATOR_TOKEN_ENV, OPERATOR_HEADER } =
  await import("../src/lib/operatorGate.ts");

function headers(value) {
  return { get: (name) => (name === "x-terminal-operator-token" ? value : null) };
}

test("unconfigured operator token denies refresh for everyone", () => {
  assert.equal(refreshAuthorized(headers("anything"), {}), false);
  assert.equal(refreshAuthorized(headers("anything"), { TERMINAL_REFRESH_OPERATOR_TOKEN: "" }), false);
  assert.equal(refreshAuthorized(headers(null), {}), false);
});

test("configured token requires an exact matching header", () => {
  const env = { TERMINAL_REFRESH_OPERATOR_TOKEN: "operator-secret" };
  assert.equal(refreshAuthorized(headers("operator-secret"), env), true);
  assert.equal(refreshAuthorized(headers("operator-secre"), env), false);
  assert.equal(refreshAuthorized(headers("operator-secret!"), env), false);
  assert.equal(refreshAuthorized(headers("wrong"), env), false);
  assert.equal(refreshAuthorized(headers(null), env), false);
  assert.equal(refreshAuthorized(headers(""), env), false);
});

test("backend API token does not double as the operator token", () => {
  const env = { MARKET_MIND_API_TOKEN: "backend-secret" };
  assert.equal(refreshAuthorized(headers("backend-secret"), env), false);
});

test("surrounding whitespace on the header is tolerated", () => {
  const env = { TERMINAL_REFRESH_OPERATOR_TOKEN: "operator-secret" };
  assert.equal(refreshAuthorized(headers("  operator-secret  "), env), true);
});

test("operatorAuthorized is the shared gate for token-bearing proxies", () => {
  assert.equal(operatorAuthorized, refreshAuthorized);
  assert.equal(OPERATOR_TOKEN_ENV, "TERMINAL_REFRESH_OPERATOR_TOKEN");
  assert.equal(OPERATOR_HEADER, "x-terminal-operator-token");
  const env = { TERMINAL_REFRESH_OPERATOR_TOKEN: "operator-secret" };
  assert.equal(operatorAuthorized(headers("operator-secret"), env), true);
  assert.equal(operatorAuthorized(headers("wrong"), env), false);
  assert.equal(operatorAuthorized(headers("operator-secret"), {}), false);
});
