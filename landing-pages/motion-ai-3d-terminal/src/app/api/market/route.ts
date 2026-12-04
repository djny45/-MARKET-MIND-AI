import { loadSnapshot } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

export async function GET() {
  const { snapshot, available, reason } = await loadSnapshot();
  return Response.json(
    { ...snapshot, available, reason },
    {
      status: available ? 200 : 503,
      headers: { "Cache-Control": "no-store, max-age=0" },
    },
  );
}
