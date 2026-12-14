/** REST client with explicit loading/empty/error states; no silent failures. */
import type { PanelPayload } from "./types";

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") ?? "";

export async function getJson<T>(
  path: string,
  signal?: AbortSignal,
): Promise<PanelPayload<T>> {
  const updatedAt = new Date().toISOString();
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      signal,
      cache: "no-store",
      headers: { Accept: "application/json" },
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      const detail =
        payload && typeof payload === "object" && typeof (payload as { detail?: unknown }).detail === "string"
          ? (payload as { detail: string }).detail
          : `HTTP ${response.status}`;
      return { state: "error", data: null as T, detail, updatedAt };
    }
    if (payload === null || payload === undefined) {
      return { state: "empty", data: null as T, detail: "Empty response", updatedAt };
    }
    return { state: "ready", data: payload as T, detail: null, updatedAt };
  } catch (error) {
    const detail =
      error instanceof Error && error.name === "AbortError"
        ? "Request cancelled"
        : error instanceof Error ? error.message : "Request failed";
    return { state: "error", data: null as T, detail, updatedAt };
  }
}

/** Treat "ready but zero rows" as an explicit empty widget state. */
export function withEmpty<T, R>(
  result: PanelPayload<T>,
  select: (data: T) => R[],
): PanelPayload<R[]> {
  if (result.state !== "ready") {
    return { state: result.state, data: [], detail: result.detail, updatedAt: result.updatedAt };
  }
  const rows = select(result.data as T);
  return rows.length
    ? { state: "ready", data: rows, detail: null, updatedAt: result.updatedAt }
    : { state: "empty", data: rows, detail: "No verified records", updatedAt: result.updatedAt };
}
