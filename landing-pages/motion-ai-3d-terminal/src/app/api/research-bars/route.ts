import { readResearchBars } from "@/lib/researchBars";

export const dynamic = "force-dynamic";

/**
 * Read-only, opt-in research bars from the operator's attested local feed.
 * Disabled by default (MARKET_MIND_RESEARCH_DB unset). No credentials, no
 * writes, no browser-side privileged access. The payload always declares its
 * provenance and staleness; it is never described as live/execution-grade.
 */
export async function GET(request: Request) {
  const url = new URL(request.url);
  const requested = url.searchParams.get("symbols");
  const symbols = (requested ?? "BTCUSD,ETHUSD,SOLUSD,BNBUSD")
    .split(",")
    .map((s) => s.trim().toUpperCase())
    .filter((s) => /^[A-Z0-9/]{3,20}$/.test(s))
    .slice(0, 12);
  const result = readResearchBars(symbols);
  // Market-structure analysis needs a coherent OHLC series, not just closing prices.
  const grouped = new Map<string, typeof result.bars>();
  for (const bar of result.bars) {
    const rows = grouped.get(bar.symbol) ?? [];
    rows.push(bar);
    grouped.set(bar.symbol, rows);
  }
  const bars = [...grouped.values()].flatMap((rows) => rows.slice(-500));
  const validBars = bars.filter((bar) =>
    [bar.open, bar.high, bar.low, bar.close, bar.volume].every(Number.isFinite) &&
    bar.low > 0 && bar.high >= Math.max(bar.open, bar.low, bar.close) &&
    bar.low <= Math.min(bar.open, bar.high, bar.close) && bar.volume >= 0
  );
  return Response.json({ ...result, bars: validBars }, {
    headers: { "Cache-Control": "no-store" },
  });
}
