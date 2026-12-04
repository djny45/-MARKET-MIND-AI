export const dynamic = "force-dynamic";

const NO_STORE = { headers: { "Cache-Control": "no-store" } };

export async function POST() {
  return Response.json(
    {
      available: false,
      signals: [],
      consensus: [],
      reason: "research scan is unavailable until provider-backed observations and validation are connected",
    },
    { ...NO_STORE, status: 503 },
  );
}
