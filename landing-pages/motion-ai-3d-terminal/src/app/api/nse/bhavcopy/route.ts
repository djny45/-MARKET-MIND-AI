import { fetchBhavcopyBars } from "@/lib/nseBhavcopy";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const url = new URL(request.url);
  const date = url.searchParams.get("date") ?? "20261216";
  const symbol = url.searchParams.get("symbol") ?? undefined;
  try {
    const result = await fetchBhavcopyBars({ date, symbol });
    return Response.json(result, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return Response.json(
      { source: "nse bhavcopy (EOD)", date: null, bars: [], detail: "bhavcopy fetch failed" },
      { status: 502, headers: { "Cache-Control": "no-store" } },
    );
  }
}
