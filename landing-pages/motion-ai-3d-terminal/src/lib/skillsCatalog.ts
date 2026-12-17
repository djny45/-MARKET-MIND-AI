/**
 * Typed client for the research skill catalog served by /api/skills.
 *
 * The catalog lists open-source-derived research playbooks (qlib-research,
 * freqtrade-backtest-research, autohedge-market-making-research,
 * tredye-market-structure-research, plus the mm-skill-* pack). Skills are
 * methodology references ONLY: this terminal never runs upstream projects,
 * never executes their code, and never claims to. Upstream links are
 * surfaced exactly when the catalog provides them — never invented here.
 */
import type { StrategyFamily } from "./backtest";

export type CatalogSkill = {
  id: string;
  name: string;
  description: string;
  path: string;
  available: boolean;
  mode: string;
  requiresExternalTools: boolean;
  /** Upstream project link when the catalog provides one; never fabricated. */
  upstream: string | null;
};

export type SkillsCatalog = {
  available: boolean;
  count: number;
  skills: CatalogSkill[];
  source: string;
  detail: string | null;
};

/** Honest empty state: never a dressed-up zero-skill catalog. */
export function unavailableCatalog(detail: string): SkillsCatalog {
  return { available: false, count: 0, skills: [], source: "unavailable", detail };
}

/** Fetch + normalize the skills list from this app's own /api/skills proxy. */
export async function fetchSkillsCatalog(
  fetchImpl: typeof fetch = fetch,
  signal?: AbortSignal,
): Promise<SkillsCatalog> {
  let response: Response;
  try {
    response = await fetchImpl("/api/skills", { cache: "no-store", signal });
  } catch {
    return unavailableCatalog("Skill catalog request failed");
  }
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok || payload === null || typeof payload !== "object") {
    const detail =
      payload && typeof payload === "object" && typeof (payload as { detail?: unknown }).detail === "string"
        ? (payload as { detail: string }).detail
        : `Skill catalog unavailable (HTTP ${response.status})`;
    return unavailableCatalog(detail);
  }
  const body = payload as {
    status?: unknown;
    count?: unknown;
    skills?: unknown;
    source?: unknown;
    detail?: unknown;
  };
  const rows = Array.isArray(body.skills) ? body.skills : [];
  const skills: CatalogSkill[] = [];
  for (const row of rows) {
    if (typeof row !== "object" || row === null) continue;
    const raw = row as Record<string, unknown>;
    if (typeof raw.id !== "string" || !raw.id) continue;
    skills.push({
      id: raw.id,
      name: typeof raw.name === "string" ? raw.name : raw.id,
      description: typeof raw.description === "string" ? raw.description : "",
      path: typeof raw.path === "string" ? raw.path : "",
      available: raw.available === true || raw.available === 1,
      mode: typeof raw.mode === "string" ? raw.mode : "catalog_only",
      requiresExternalTools: raw.requires_external_tools === true || raw.requires_external_tools === 1,
      upstream: typeof raw.upstream === "string" && /^https:\/\//.test(raw.upstream) ? raw.upstream : null,
    });
  }
  if (skills.length === 0) {
    return unavailableCatalog(
      typeof body.detail === "string" ? body.detail : "Skill catalog returned no allowlisted skills",
    );
  }
  return {
    available: true,
    count: typeof body.count === "number" ? body.count : skills.length,
    skills,
    source: typeof body.source === "string" ? body.source : "api",
    detail: null,
  };
}

export function findSkill(catalog: SkillsCatalog, id: string): CatalogSkill | null {
  return catalog.skills.find((skill) => skill.id === id) ?? null;
}

// ---------------------------------------------------------------------------
// Strategy family -> open-source-derived methodology mapping (documented).
//
// Every replay in the terminal follows ONE shared backtest discipline and
// ONE family methodology, both derived from allowlisted catalog playbooks:
//   - freqtrade-backtest-research : the discipline of every replay — fees,
//     slippage, no lookahead, deterministic reproduction (freqtrade-derived,
//     research-only; we do not run freqtrade itself).
//   - trend_sma / momentum_roc / mean_reversion_z
//     -> qlib-research : chronological evaluation and reproducible
//        experiment design (qlib-derived; microsoft/qlib is the upstream).
//   - breakout_nbar -> tredye-market-structure-research : multi-venue
//        market-structure playbooks.
//   - volatility_atr -> autohedge-market-making-research : historical
//        market-making replay methodology.
// ---------------------------------------------------------------------------

export const BACKTEST_DISCIPLINE_SKILL = "freqtrade-backtest-research";

export const METHOD_BY_FAMILY: Record<StrategyFamily, string> = {
  trend_sma: "qlib-research",
  momentum_roc: "qlib-research",
  mean_reversion_z: "qlib-research",
  breakout_nbar: "tredye-market-structure-research",
  volatility_atr: "autohedge-market-making-research",
  chart_pattern: "tredye-market-structure-research",
};

export const FAMILY_METHOD_SKILLS = [
  "qlib-research",
  "tredye-market-structure-research",
  "autohedge-market-making-research",
];

/** Provenance label for any methodology mention. */
export const METHOD_PROVENANCE = "derived methodology · research-only";

/**
 * Methodology line rendered under backtest results, e.g.
 * 'methodology: freqtrade-backtest-research · fees 2bps · no lookahead · walk-forward windowing · family method: qlib-research'.
 */
export function methodologyLine(family: StrategyFamily, feeBps: number): string {
  return (
    `methodology: ${BACKTEST_DISCIPLINE_SKILL} · fees ${feeBps}bps · no lookahead · walk-forward windowing` +
    ` · family method: ${METHOD_BY_FAMILY[family]}`
  );
}

/**
 * Council-facing methods summary: lists the catalog-provided skills and their
 * upstream links only when the catalog actually provides them. When the
 * catalog is unreachable, the method names still come from the documented
 * in-code mapping, but links are withheld and that is stated.
 */
export function methodsSummary(catalog: SkillsCatalog): string {
  const ids = [BACKTEST_DISCIPLINE_SKILL, ...FAMILY_METHOD_SKILLS];
  // Preserve the catalog's order so the summary reflects the upstream
  // listing rather than an arbitrary local ordering.
  const parts = catalog.skills
    .filter((skill) => ids.includes(skill.id))
    .map((skill) => {
      const host = skill.upstream ? ` (${skill.upstream.replace(/^https?:\/\//, "")})` : "";
      return `${skill.id}${host}`;
    });
  const listed = parts.filter((part) => part !== null);
  if (listed.length === 0) {
    return `methods (in-code mapping, catalog unreachable): ${ids.join(" · ")} · links withheld until the catalog is available`;
  }
  return `methods: ${listed.join(" · ")} · research-only`;
}
