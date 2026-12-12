/**
 * Operator gate for state-changing terminal proxy actions.
 *
 * `GET /api/research-bars?refresh=true` makes this server POST to the
 * backend's ingestion endpoint using the server-side
 * MARKET_MIND_API_TOKEN. Without a gate, any unauthenticated caller who
 * can reach the terminal could trigger provider ingestion (rate-limit /
 * cost amplification) through our own credential.
 *
 * Fail closed: refresh is authorized only when the operator has configured
 * TERMINAL_REFRESH_OPERATOR_TOKEN (server-side, never in browser code) AND
 * the caller presents it in the `x-terminal-operator-token` header.
 * Ordinary read-only requests (refresh omitted/false) are unaffected.
 */

export const OPERATOR_TOKEN_ENV = "TERMINAL_REFRESH_OPERATOR_TOKEN";
export const OPERATOR_HEADER = "x-terminal-operator-token";

function constantTimeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let mismatch = 0;
  for (let i = 0; i < a.length; i += 1) {
    mismatch |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return mismatch === 0;
}

/**
 * @param headers request headers (anything with a case-insensitive get)
 * @param env server environment; defaults to process.env
 */
export function operatorAuthorized(
  headers: { get(name: string): string | null },
  env: Record<string, string | undefined> = process.env,
): boolean {
  const expected = env[OPERATOR_TOKEN_ENV]?.trim();
  // Unconfigured gate = refresh denied for everyone, even if a caller
  // guesses a header value. Never fall back to the backend API token.
  if (!expected) return false;
  const supplied = headers.get(OPERATOR_HEADER)?.trim();
  if (!supplied) return false;
  return constantTimeEqual(supplied, expected);
}

/** Backwards-compatible name used by the research-bars refresh route. */
export const refreshAuthorized = operatorAuthorized;
