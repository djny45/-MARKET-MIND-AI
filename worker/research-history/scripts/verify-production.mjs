#!/usr/bin/env node
/**
 * Production verification for the Cloudflare historical research Worker.
 *
 * Safe defaults:
 * - Read-only unless `--write` is supplied.
 * - Requires the exact approved Worker hostname and HTTPS.
 * - Never prints tokens or arbitrary upstream URLs.
 * - A write only inserts a clearly labelled, non-market verification fixture.
 *
 * Usage:
 *   node --experimental-strip-types scripts/verify-production.mjs
 *   node --experimental-strip-types scripts/verify-production.mjs --write
 *   node --experimental-strip-types scripts/verify-production.mjs \
 *     --target=terminal --write
 *
 * Environment:
 *   Worker target:
 *     MARKET_MIND_HISTORY_API_URL   approved Worker origin
 *     MARKET_MIND_HISTORY_API_TOKEN Worker bearer token
 *   Terminal target:
 *     MARKET_MIND_TERMINAL_URL      deployed terminal origin
 *     MARKET_MIND_HISTORY_API_URL   approved Worker origin (for provenance)
 *     MARKET_MIND_INGEST_TOKEN      operator ingest token (write only)
 *
 * Exit codes: 0 pass, 1 verification failure, 2 configuration error,
 * 3 unsafe target.
 */

export const APPROVED_WORKER_HOST =
  "market-mind-research-api.market-mind-research.workers.dev";

export const FIXTURE = {
  symbol: "PHASE3TEST",
  interval: "4h",
  timestamp: "2026-01-02T00:00:00.000Z",
  retrieved_at: "2026-01-02T00:05:00.000Z",
  open: 100,
  high: 110,
  low: 95,
  close: 105,
  volume: 1234,
  source: "phase3-verification-fixture",
  status: "historical",
};

export class VerificationError extends Error {
  constructor(message, exitCode = 1) {
    super(message);
    this.name = "VerificationError";
    this.exitCode = exitCode;
  }
}

function canonicalUtc(value) {
  if (typeof value !== "string" || !value.trim()) return null;
  const milliseconds = Date.parse(value);
  if (!Number.isFinite(milliseconds)) return null;
  return new Date(milliseconds).toISOString();
}

function isFiniteNumber(value) {
  return typeof value === "number" && Number.isFinite(value);
}

/** Validate one stored bar's provenance without trusting the API status. */
export function validateBar(bar) {
  if (!bar || typeof bar !== "object") return "bar is not an object";
  const timestamp = canonicalUtc(bar.timestamp);
  const retrievedAt = canonicalUtc(bar.retrieved_at);
  if (!timestamp) return "timestamp is not a parseable UTC value";
  if (!retrievedAt) return "retrieved_at is not a parseable UTC value";
  if (timestamp !== bar.timestamp) return "timestamp is not canonical UTC";
  if (retrievedAt !== bar.retrieved_at) return "retrieved_at is not canonical UTC";
  if (Date.parse(retrievedAt) < Date.parse(timestamp)) {
    return "retrieved_at precedes the event timestamp";
  }
  const values = [bar.open, bar.high, bar.low, bar.close, bar.volume];
  if (!values.every(isFiniteNumber)) return "OHLCV must be finite numbers";
  const [open, high, low, close, volume] = values;
  if (low <= 0 || volume < 0) return "low must be positive and volume non-negative";
  if (high < Math.max(open, low, close)) return "high does not bound OHLC";
  if (low > Math.min(open, high, close)) return "low does not bound OHLC";
  if (typeof bar.source !== "string" || !bar.source.trim()) return "source is missing";
  if (bar.status !== "historical") return "status is not historical";
  return null;
}

/** Validate a Worker payload's identity, ordering and per-bar provenance. */
export function validatePayload(payload, expected) {
  if (!payload || typeof payload !== "object") return ["payload is not an object"];
  const errors = [];
  if (payload.symbol !== expected.symbol) errors.push("symbol identity mismatch");
  if (payload.interval !== expected.interval) errors.push("interval identity mismatch");
  if (!Array.isArray(payload.bars)) {
    errors.push("bars is not an array");
    return errors;
  }
  const seen = new Set();
  let previous = -Infinity;
  for (const bar of payload.bars) {
    const problem = validateBar(bar);
    if (problem) {
      errors.push(`${bar?.timestamp ?? "unknown"}: ${problem}`);
      continue;
    }
    const observationKey = `${bar.timestamp}|${bar.source}`;
    if (seen.has(observationKey)) errors.push(`duplicate observation ${observationKey}`);
    seen.add(observationKey);
    const current = Date.parse(bar.timestamp);
    if (current < previous) errors.push("bars are not sorted ascending");
    previous = current;
  }
  if (payload.available === true && payload.bars.length === 0) {
    errors.push("available=true with no bars");
  }
  if (payload.available === false && payload.bars.length > 0) {
    errors.push("available=false with bars");
  }
  if (payload.status !== (payload.bars.length ? "historical" : "unavailable")) {
    errors.push("status does not match bar presence");
  }
  if (payload.count !== payload.bars.length) errors.push("count does not match bars");
  if (payload.bars.length) {
    const sources = new Set(payload.bars.map((bar) => bar.source));
    const expectedSource = sources.size === 1 ? [...sources][0] : "mixed";
    if (payload.source !== expectedSource) errors.push("top-level source is not derived from bars");
  } else if (payload.source !== null) {
    errors.push("empty payload must not declare a source");
  }
  return errors;
}

function requireHttpsOrigin(raw, name, expectedHost) {
  if (!raw || !raw.trim()) {
    throw new VerificationError(`${name} is not configured`, 2);
  }
  let url;
  try {
    url = new URL(raw.trim());
  } catch {
    throw new VerificationError(`${name} is not a valid URL`, 2);
  }
  if (url.protocol !== "https:") {
    throw new VerificationError(`${name} must use HTTPS`, 3);
  }
  if (expectedHost && url.hostname.toLowerCase() !== expectedHost) {
    throw new VerificationError(`${name} is not the approved Worker host`, 3);
  }
  if (url.username || url.password || url.search || url.hash) {
    throw new VerificationError(`${name} must not contain credentials, query or fragment`, 3);
  }
  return url.origin;
}

export function readConfig(env, target = "worker") {
  if (target === "terminal") {
    const terminalBase = requireHttpsOrigin(env.MARKET_MIND_TERMINAL_URL, "MARKET_MIND_TERMINAL_URL");
    requireHttpsOrigin(
      env.MARKET_MIND_HISTORY_API_URL,
      "MARKET_MIND_HISTORY_API_URL",
      APPROVED_WORKER_HOST,
    );
    return {
      target,
      base: terminalBase,
      token: null,
      ingestToken: env.MARKET_MIND_INGEST_TOKEN?.trim() || null,
    };
  }
  if (target !== "worker") {
    throw new VerificationError("target must be worker or terminal", 2);
  }
  const base = requireHttpsOrigin(
    env.MARKET_MIND_HISTORY_API_URL,
    "MARKET_MIND_HISTORY_API_URL",
    APPROVED_WORKER_HOST,
  );
  const token = env.MARKET_MIND_HISTORY_API_TOKEN?.trim();
  if (!token) throw new VerificationError("MARKET_MIND_HISTORY_API_TOKEN is not configured", 2);
  return { target, base, token, ingestToken: null };
}

function workerUrl(config, symbol, interval) {
  const query = new URLSearchParams({ symbol, interval, limit: "500" });
  return `${config.base}/api/terminal/research-bars?${query.toString()}`;
}

function terminalUrl(config, symbol, interval) {
  const query = new URLSearchParams({ symbols: symbol, interval });
  return `${config.base}/api/research-bars?${query.toString()}`;
}

function requestUrl(config, symbol, interval) {
  return config.target === "terminal"
    ? terminalUrl(config, symbol, interval)
    : workerUrl(config, symbol, interval);
}

async function parse(response) {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

/** Verify unauthenticated rejection; only meaningful for the direct Worker. */
export async function verifyUnauthenticated(config, fetchImpl = fetch, symbol = FIXTURE.symbol) {
  if (config.target !== "worker") {
    return { skipped: true, reason: "terminal read route is intentionally same-origin" };
  }
  const response = await fetchImpl(workerUrl(config, symbol, FIXTURE.interval));
  if (response.status !== 401 && response.status !== 403) {
    throw new VerificationError(
      `unauthenticated GET returned HTTP ${response.status}; expected 401 or 403`,
    );
  }
  return { status: response.status, rejected: true };
}

async function authorizedFetch(config, method, symbol, interval, body, fetchImpl = fetch) {
  const headers = { Accept: "application/json" };
  if (config.target === "terminal") {
    if (method === "POST") {
      if (!config.ingestToken) {
        throw new VerificationError("MARKET_MIND_INGEST_TOKEN is required for --write", 2);
      }
      headers["Content-Type"] = "application/json";
      headers["x-market-mind-ingest-token"] = config.ingestToken;
    }
  } else {
    headers.Authorization = `Bearer ${config.token}`;
    if (method === "POST") headers["Content-Type"] = "application/json";
  }
  const response = await fetchImpl(requestUrl(config, symbol, interval), {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  return { status: response.status, payload: await parse(response) };
}

async function read(config, symbol, interval, fetchImpl) {
  const { status, payload } = await authorizedFetch(config, "GET", symbol, interval, undefined, fetchImpl);
  if (status !== 200) {
    throw new VerificationError(
      `authenticated GET returned HTTP ${status}: ${payload?.detail ?? "no detail"}`,
    );
  }
  const errors = validatePayload(payload, { symbol, interval });
  if (errors.length) throw new VerificationError(`GET payload invalid: ${errors.join("; ")}`);
  return payload;
}

function findFixture(payload) {
  return payload.bars.find((bar) => bar.timestamp === FIXTURE.timestamp) ?? null;
}

/** Read-only check. */
export async function verifyReadOnly(config, { symbol = FIXTURE.symbol, fetchImpl = fetch } = {}) {
  const payload = await read(config, symbol, FIXTURE.interval, fetchImpl);
  return {
    symbol: payload.symbol,
    interval: payload.interval,
    status: payload.status,
    available: payload.available,
    count: payload.count,
    sources: [...new Set(payload.bars.map((bar) => bar.source))],
    newest_retrieved_at: payload.retrieved_at,
    scoped_to: "requested symbol and interval only",
  };
}

/** Write fixture, read it back, then prove upsert does not duplicate. */
export async function verifyWrite(config, fetchImpl = fetch) {
  const before = await read(config, FIXTURE.symbol, FIXTURE.interval, fetchImpl);
  const first = await authorizedFetch(
    config, "POST", FIXTURE.symbol, FIXTURE.interval, { bars: [FIXTURE] }, fetchImpl,
  );
  if (first.status !== 200) {
    throw new VerificationError(
      `fixture POST returned HTTP ${first.status}: ${first.payload?.detail ?? "no detail"}`,
    );
  }
  const afterFirst = await read(config, FIXTURE.symbol, FIXTURE.interval, fetchImpl);
  const stored = findFixture(afterFirst);
  if (!stored) throw new VerificationError("POST read-back did not return the fixture candle");
  if (
    stored.close !== FIXTURE.close
    || stored.source !== FIXTURE.source
    || stored.timestamp !== FIXTURE.timestamp
    || stored.retrieved_at !== FIXTURE.retrieved_at
  ) {
    throw new VerificationError("POST read-back values do not match the fixture");
  }

  const updated = {
    ...FIXTURE,
    close: 106,
    high: 112,
    retrieved_at: "2026-01-02T00:10:00.000Z",
  };
  const second = await authorizedFetch(
    config, "POST", FIXTURE.symbol, FIXTURE.interval, { bars: [updated] }, fetchImpl,
  );
  if (second.status !== 200) {
    throw new VerificationError(
      `duplicate POST returned HTTP ${second.status}: ${second.payload?.detail ?? "no detail"}`,
    );
  }
  const afterSecond = await read(config, FIXTURE.symbol, FIXTURE.interval, fetchImpl);
  const updatedStored = findFixture(afterSecond);
  if (!updatedStored) throw new VerificationError("upsert read-back lost the fixture candle");
  if (updatedStored.close !== updated.close) {
    throw new VerificationError("upsert did not update the existing candle");
  }
  if (afterSecond.count !== afterFirst.count) {
    throw new VerificationError(
      `upsert changed scoped row count ${afterFirst.count} -> ${afterSecond.count}`,
    );
  }
  return {
    symbol: FIXTURE.symbol,
    interval: FIXTURE.interval,
    count_before: before.count,
    count_after_first: afterFirst.count,
    count_after_upsert: afterSecond.count,
    fixture_timestamp: FIXTURE.timestamp,
    updated_close: updatedStored.close,
    source: updatedStored.source,
    duplicate_prevented: afterSecond.count === afterFirst.count,
  };
}

export async function runVerification({
  env = process.env,
  argv = process.argv.slice(2),
  fetchImpl = fetch,
} = {}) {
  const write = argv.includes("--write");
  const targetArg = argv.find((item) => item.startsWith("--target="));
  const target = targetArg ? targetArg.split("=")[1] : "worker";
  const symbolArg = argv.find((item) => item.startsWith("--symbol="));
  const symbol = (symbolArg ? symbolArg.split("=")[1] : FIXTURE.symbol).toUpperCase();
  if (!/^[A-Z0-9]{2,10}(?:\/[A-Z0-9]{2,10})?$/.test(symbol)) {
    throw new VerificationError("symbol is invalid", 2);
  }

  const config = readConfig(env, target);
  const result = {
    verified_at: new Date().toISOString(),
    target,
    write,
    symbol,
    unauthenticated: await verifyUnauthenticated(config, fetchImpl, symbol),
    read_only: await verifyReadOnly(config, { symbol, fetchImpl }),
  };
  if (write) result.write_verification = await verifyWrite(config, fetchImpl);
  return result;
}

async function main() {
  try {
    const result = await runVerification();
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    if (result.write) {
      process.stdout.write(
        "Scoped row count verified. For the global D1 row count, run the documented "
        + "wrangler d1 execute command with owner authorization.\n",
      );
    }
  } catch (error) {
    const exitCode = error instanceof VerificationError ? error.exitCode : 1;
    process.stderr.write(`${exitCode === 2 ? "CONFIG" : "FAIL"}: ${error.message}\n`);
    if (exitCode === 2) {
      process.stderr.write(
        "Set MARKET_MIND_HISTORY_API_URL and MARKET_MIND_HISTORY_API_TOKEN "
        + "(and MARKET_MIND_INGEST_TOKEN for --target=terminal --write) in the "
        + "owner-controlled environment. No request was sent.\n",
      );
    }
    process.exitCode = exitCode;
  }
}

const invokedDirectly = process.argv[1]?.endsWith("verify-production.mjs");
if (invokedDirectly) void main();