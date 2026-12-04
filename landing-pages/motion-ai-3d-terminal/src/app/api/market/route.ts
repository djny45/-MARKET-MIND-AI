import { loadSnapshot } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

export async function GET() {
  const { snapshot, unavailable, reason } = await loadSnapshot();
  return Response.json(
    { ...snapshot, unavailable, reason },
    { status: unavailable ? 503 : 200, headers: { "Cache-Control": "no-store, max-age=0" } },
  );
}
