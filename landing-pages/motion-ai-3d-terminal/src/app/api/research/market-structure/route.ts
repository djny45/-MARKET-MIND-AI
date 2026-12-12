import { handleMarketStructureRequest } from "../../../../lib/marketStructureProxy";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  return handleMarketStructureRequest(request);
}
