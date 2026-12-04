import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

/** Agent simulation is disabled until real, auditable agent telemetry exists. */
export async function GET() {
  return NextResponse.json(
    {
      status: "unavailable",
      detail: "No verified autonomous-agent telemetry service is connected.",
      items: [],
      total: 0,
      page: 1,
      perPage: 12,
      totalPages: 0,
      dataOrigin: "unavailable",
    },
    { status: 503, headers: { "Cache-Control": "no-store" } },
  );
}
