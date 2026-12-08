import { getBackendJson } from "../../../../lib/backendResearch.ts";

export const dynamic = "force-dynamic";

/**
 * Read-only aggregation of existing research workflows, provider quality and
 * integration status. This route does not enqueue tasks or execute research.
 */
export async function GET() {
  const [topics, providers, integrations] = await Promise.all([
    getBackendJson("/api/intelligence/research/topics"),
    getBackendJson("/api/terminal/providers"),
    getBackendJson("/api/integrations/status"),
  ]);

  const results = { topics, providers, integrations };
  const failures = Object.entries(results)
    .filter(([, result]) => !result.ok)
    .map(([name, result]) => ({
      name,
      status: result.status,
      payload: result.payload,
    }));
  if (failures.length === Object.keys(results).length) {
    return Response.json(
      {
        status: "unavailable",
        detail: "Research intelligence APIs are unavailable",
        failures,
      },
      { status: failures[0]?.status ?? 503, headers: { "Cache-Control": "no-store" } },
    );
  }

  const topicPayload = topics.ok ? topics.payload as { topics?: unknown } : null;
  const topicNames = Array.isArray(topicPayload?.topics)
    ? topicPayload.topics.filter((item): item is string => typeof item === "string").slice(0, 12)
    : [];
  const skillResults = await Promise.all(
    topicNames.map((topic) => getBackendJson("/api/intelligence/research/skill", { topic })),
  );
  const skills = skillResults.map((result, index) => ({
    topic: topicNames[index],
    available: result.ok,
    ...(result.ok && result.payload && typeof result.payload === "object"
      ? result.payload as Record<string, unknown>
      : { detail: result.payload }),
  }));

  return Response.json(
    {
      status: "ok",
      topics: topics.ok ? topics.payload : null,
      skills,
      providers: providers.ok ? providers.payload : null,
      integrations: integrations.ok ? integrations.payload : null,
      failures,
      execution: { broker_execution: false, real_money: false },
    },
    { headers: { "Cache-Control": "no-store" } },
  );
}