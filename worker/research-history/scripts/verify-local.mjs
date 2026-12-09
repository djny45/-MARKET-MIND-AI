#!/usr/bin/env node
/**
 * Local workerd integration verification for the historical research Worker.
 *
 * Requires `wrangler dev --local` to be running with a local D1 migration and
 * a known local API_TOKEN. Start it with
 * `--var ALLOWED_INGESTION_SOURCES=phase3-verification-fixture` so the local
 * fixture source is explicitly allowlisted. Never use this script against
 * production: it writes a clearly labelled non-market fixture.
 */
import {
  FIXTURE,
  validateBar,
  validatePayload,
} from "./verify-production.mjs";

const BASE = (process.env.MARKET_MIND_LOCAL_WORKER_URL ?? "http://127.0.0.1:8787").replace(/\/$/, "");
const TOKEN = process.env.MARKET_MIND_LOCAL_WORKER_TOKEN ?? "local-test-token";
const PATH = "/api/terminal/research-bars";

if (!/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(BASE)) {
  process.stderr.write("Local verifier only accepts a loopback HTTP origin.\n");
  process.exit(3);
}

function url(params) {
  return `${BASE}${PATH}?${new URLSearchParams(params).toString()}`;
}

async function call(method, params, body, authorized = true) {
  const headers = { Accept: "application/json" };
  if (authorized) headers.Authorization = `Bearer ${TOKEN}`;
  if (method === "POST") headers["Content-Type"] = "application/json";
  const response = await fetch(url(params), {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  const text = await response.text();
  return { status: response.status, payload: text ? JSON.parse(text) : null };
}

const params = { symbol: FIXTURE.symbol, interval: FIXTURE.interval, limit: "500" };
const expected = { symbol: FIXTURE.symbol, interval: FIXTURE.interval };
const evidence = { verified_at: new Date().toISOString(), base: BASE, checks: {} };

async function main() {
  const unauth = await call("GET", params, undefined, false);
  evidence.checks.unauthenticated_get_rejected = unauth.status === 401 || unauth.status === 403;
  evidence.unauthenticated_status = unauth.status;

  const before = await call("GET", params);
  evidence.checks.initial_read_200 = before.status === 200;
  evidence.checks.initial_empty = before.payload?.count === 0 && before.payload?.bars?.length === 0;
  evidence.count_before = before.payload?.count ?? null;

  const firstPost = await call("POST", params, { bars: [FIXTURE] });
  evidence.checks.first_post_200 = firstPost.status === 200;
  evidence.count_after_first = firstPost.payload?.count ?? null;

  const afterFirst = await call("GET", params);
  const firstErrors = validatePayload(afterFirst.payload, expected);
  evidence.checks.readback_provenance_valid = firstErrors.length === 0;
  const stored = afterFirst.payload?.bars?.find((bar) => bar.timestamp === FIXTURE.timestamp) ?? null;
  evidence.checks.fixture_values_match = Boolean(
    stored
    && stored.close === FIXTURE.close
    && stored.source === FIXTURE.source
    && stored.retrieved_at === FIXTURE.retrieved_at
    && validateBar(stored) === null,
  );
  evidence.stored_bar = stored;

  const updated = {
    ...FIXTURE,
    close: 106,
    high: 112,
    retrieved_at: "2026-01-02T00:10:00.000Z",
  };
  const secondPost = await call("POST", params, { bars: [updated] });
  evidence.checks.upsert_post_200 = secondPost.status === 200;

  const afterSecond = await call("GET", params);
  const secondErrors = validatePayload(afterSecond.payload, expected);
  evidence.checks.upsert_provenance_valid = secondErrors.length === 0;
  evidence.count_after_upsert = afterSecond.payload?.count ?? null;
  evidence.checks.upsert_no_duplicate = afterSecond.payload?.count === afterFirst.payload?.count;
  const updatedStored = afterSecond.payload?.bars?.find((bar) => bar.timestamp === FIXTURE.timestamp) ?? null;
  evidence.checks.upsert_value_updated = updatedStored?.close === 106;
  evidence.updated_bar = updatedStored;

  evidence.all_pass = Object.values(evidence.checks).every(Boolean);
  process.stdout.write(`${JSON.stringify(evidence, null, 2)}\n`);
  if (!evidence.all_pass) process.exitCode = 1;
}

main().catch((error) => {
  process.stderr.write(`FAIL: ${error instanceof Error ? error.message : String(error)}\n`);
  process.exitCode = 1;
});