import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

/**
 * Swarm scanning has intentionally been disabled. The current profile grid is
 * descriptive UI metadata, not a verified autonomous-agent execution system.
 * No synthetic signals are generated when market data is unavailable.
 */
export async function POST() {
  return NextResponse.json(
    {
      status: "disabled",
      detail: "Simulated swarm scanning is disabled. Provider-backed research observations are required.",
      signals: [],
      consensus: [],
      dataOrigin: "unavailable",
    },
    { status: 409, headers: { "Cache-Control": "no-store" } },
  );
}
