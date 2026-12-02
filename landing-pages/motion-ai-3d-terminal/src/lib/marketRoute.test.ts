import { afterEach, describe, expect, it, vi } from "vitest";

const loadSnapshot = vi.fn();

vi.mock("@/lib/snapshot", () => ({
  loadSnapshot: () => loadSnapshot(),
}));

describe("GET /api/market", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("returns 503 when the database falls back to a synthetic snapshot", async () => {
    loadSnapshot.mockResolvedValue({
      snapshot: { dataOrigin: "demo-synthetic" },
      demo: true,
      reason: "database unavailable or not configured",
    });

    const { GET } = await import("@/app/api/market/route");
    const response = await GET();

    expect(response.status).toBe(503);
    await expect(response.json()).resolves.toMatchObject({
      status: "unavailable",
      operational: false,
      dataOrigin: "unavailable",
      reason: "database unavailable or not configured",
    });
    expect(response.headers.get("cache-control")).toBe("no-store, max-age=0");
  });

  it("returns 503 when a database-backed snapshot is still simulated", async () => {
    loadSnapshot.mockResolvedValue({
      snapshot: { dataOrigin: "database-simulated" },
      demo: false,
      reason: null,
    });

    const { GET } = await import("@/app/api/market/route");
    const response = await GET();

    expect(response.status).toBe(503);
    await expect(response.json()).resolves.toMatchObject({
      status: "unavailable",
      operational: false,
      dataOrigin: "database-simulated",
    });
  });

  it.each(["provider-live", "provider-delayed"])(
    "returns a successful operational response only for %s data",
    async (dataOrigin) => {
      loadSnapshot.mockResolvedValue({
        snapshot: {
          dataOrigin,
          asOf: "2026-12-03T00:00:00.000Z",
          instruments: [],
        },
        demo: false,
        reason: null,
      });

      const { GET } = await import("@/app/api/market/route");
      const response = await GET();

      expect(response.status).toBe(200);
      await expect(response.json()).resolves.toMatchObject({
        status: "available",
        operational: true,
        dataOrigin,
      });
    },
  );

  it("returns a generic 503 when snapshot loading throws", async () => {
    loadSnapshot.mockRejectedValue(new Error("internal database address"));

    const { GET } = await import("@/app/api/market/route");
    const response = await GET();

    expect(response.status).toBe(503);
    const body = await response.json();
    expect(body).toMatchObject({
      status: "unavailable",
      operational: false,
    });
    expect(JSON.stringify(body)).not.toContain("internal database address");
  });
});
