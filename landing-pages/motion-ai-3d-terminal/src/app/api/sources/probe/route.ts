import { DATA_SOURCES, type DataSource, type SourceStatus } from "@/lib/dataSources";

export const dynamic = "force-dynamic";

const TIMEOUT_MS = 6000;

function toStatus(source: DataSource, patch: Partial<SourceStatus>): SourceStatus {
  return {
    id: source.id,
    name: source.name,
    url: source.url,
    kind: source.kind,
    requiresKey: source.requiresKey,
    feeds: source.feeds,
    state: "skipped",
    ...patch,
  };
}

async function probe(source: DataSource): Promise<SourceStatus> {
  if (source.requiresKey) {
    return toStatus(source, { state: "key_required", detail: "provider requires credentials" });
  }
  if (source.url.startsWith("wss://")) {
    return toStatus(source, { state: "skipped", detail: "websocket — not probed over HTTP" });
  }
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
    const response = await fetch(source.url, {
      signal: controller.signal,
      headers: { "user-agent": "Mozilla/5.0 terminal-probe", accept: "*/*" },
    });
    clearTimeout(timer);
    const redirect = response.status >= 300 && response.status < 400;
    const ok = response.ok || redirect;
    return toStatus(source, {
      state: "probed",
      httpStatus: response.status,
      ok,
      detail: ok ? (redirect ? "reachable (redirect)" : "reachable") : `HTTP ${response.status}`,
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : "probe failed";
    return toStatus(source, { state: "probed", ok: false, detail: message.slice(0, 120) });
  }
}

export async function GET() {
  const queue = [...DATA_SOURCES];
  const statuses: SourceStatus[] = [];
  const workers = Array.from({ length: 6 }, async () => {
    while (queue.length > 0) {
      const source = queue.shift()!;
      statuses.push(await probe(source));
    }
  });
  await Promise.all(workers);
  statuses.sort((a, b) => a.id.localeCompare(b.id));
  return Response.json(
    { generatedAt: new Date().toISOString(), sources: statuses },
    { headers: { "Cache-Control": "no-store" } },
  );
}
