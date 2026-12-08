import { backendJsonResponse, getBackendJson } from "../../../../lib/backendResearch.ts";

export const dynamic = "force-dynamic";

/** Read-only proxy for the existing funding/OI/liquidation research snapshot. */
export async function GET(request: Request) {
  const url = new URL(request.url);
  const symbol = (url.searchParams.get("symbol") ?? "BTC-USDT-SWAP")
    .trim()
    .toUpperCase();
  const includeHyperliquid = url.searchParams.get("include_hyperliquid") !== "false";
  const parts = symbol.split("-");
  if (
    symbol.length > 32
    || parts.length !== 3
    || parts[2] !== "SWAP"
    || !parts.every((part) => /^[A-Z0-9]{2,15}$/.test(part))
  ) {
    return Response.json(
      { detail: "symbol must be an OKX perpetual swap such as BTC-USDT-SWAP" },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }
  const result = await getBackendJson("/api/research/derivatives/snapshot", {
    symbol,
    include_hyperliquid: String(includeHyperliquid),
  });
  return backendJsonResponse(result);
}