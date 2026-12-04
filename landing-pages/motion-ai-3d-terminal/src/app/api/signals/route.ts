export const dynamic = "force-dynamic";

export async function GET() {
  return Response.json(
    { signals: [], available: false, reason: "verified research signals are not connected" },
    { status: 503, headers: { "Cache-Control": "no-store" } },
  );
}
