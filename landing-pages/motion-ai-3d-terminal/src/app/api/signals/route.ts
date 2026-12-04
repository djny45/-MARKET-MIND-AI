import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

/** No synthetic or database-simulated signal feed is served. */
export async function GET() {
  return NextResponse.json(
    {
      status: "unavailable",
      detail: "No verified provider-backed research signals are connected.",
      signals: [],
      dataOrigin: "unavailable",
    },
    { status: 503, headers: { "Cache-Control": "no-store" } },
  );
}
