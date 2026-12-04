import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

/** Synthetic agent identities and performance records are not served. */
export async function GET() {
  return NextResponse.json(
    {
      status: "unavailable",
      detail: "No verified autonomous-agent telemetry service is connected.",
      dataOrigin: "unavailable",
    },
    { status: 503, headers: { "Cache-Control": "no-store" } },
  );
}
