import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

/** Reports readiness without presenting missing data as a demo market. */
export async function GET() {
  return NextResponse.json(
    {
      ok: false,
      database: "unconfigured",
      dataOrigin: "unavailable",
      demoMode: false,
      detail: "No production market-data database or verified provider service is connected.",
      remediation: "Configure the production history API, persistent storage, and approved provider adapters before release.",
      agents: { ready: false, source: "unavailable" },
    },
    { status: 503, headers: { "Cache-Control": "no-store" } },
  );
}
