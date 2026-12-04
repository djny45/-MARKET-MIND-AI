export const dynamic = "force-dynamic";

const NO_STORE = { headers: { "Cache-Control": "no-store" } };

export async function GET(request: Request) {
  const url = new URL(request.url);
  const page = Math.max(1, Number(url.searchParams.get("page") ?? "1") || 1);
  const perPage = Math.min(60, Math.max(1, Number(url.searchParams.get("perPage") ?? "12") || 12));
  return Response.json(
    { items: [], total: 0, page, perPage, totalPages: 0, available: false, reason: "verified agent records are not connected" },
    { ...NO_STORE, status: 503 },
  );
}
