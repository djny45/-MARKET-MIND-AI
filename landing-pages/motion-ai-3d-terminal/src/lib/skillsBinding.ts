/**
 * Compulsory skill binding — every agent must run only with a skill that is
 * present in the catalog AND sourced from GitHub.
 *
 * The policy is enforced at run time: agents whose required skill is missing,
 * unavailable, or has no GitHub upstream are excluded from league runs and are
 * reported as unbound. Nothing is fabricated: if the catalog exposes no
 * GitHub-linked skills, the honest result is that no agent is runnable until
 * upstream links exist.
 */
import type { SkillsCatalog } from "./skillsCatalog";
import type { TemplateWorker } from "./agentRegistry";

export type SkillBindingPolicy = {
  requireGitHub: boolean;
  /** Optional repo slug (owner/name) that upstream links must match. */
  githubRepo: string | null;
};

export type BindingStatus = "bound" | "unbound_no_skill" | "unbound_not_github" | "catalog_unavailable";

export type AgentSkillBinding = {
  agentId: string;
  callsign: string;
  skillId: string | null;
  status: BindingStatus;
  upstream: string | null;
};

export function defaultPolicy(): SkillBindingPolicy {
  return { requireGitHub: true, githubRepo: null };
}

function githubSlug(upstream: string): string | null {
  if (!/^https:\/\/github\.com\//i.test(upstream)) return null;
  const match = upstream.replace(/^https:\/\/(www\.)?github\.com\//i, "").split(/[/?#]/)[0];
  const parts = match.split("/");
  if (parts.length < 2) return null;
  return `${parts[0]}/${parts[1]}`.toLowerCase();
}

function isGitHubBacked(upstream: string | null, policy: SkillBindingPolicy): boolean {
  if (!policy.requireGitHub) return true;
  if (!upstream) return false;
  if (!/^https:\/\/github\.com\//i.test(upstream)) return false;
  if (!policy.githubRepo) return true;
  return githubSlug(upstream) === policy.githubRepo.toLowerCase();
}

export function resolveSkillBindings(
  workers: TemplateWorker[],
  catalog: SkillsCatalog | null,
  policy: SkillBindingPolicy = defaultPolicy(),
): AgentSkillBinding[] {
  if (!catalog || !catalog.available) {
    return workers.map((worker) => ({
      agentId: worker.id,
      callsign: worker.name,
      skillId: worker.skill_refs[0] ?? null,
      status: "catalog_unavailable",
      upstream: null,
    }));
  }
  const byId = new Map(catalog.skills.map((skill) => [skill.id, skill]));
  return workers.map((worker) => {
    const skillId = worker.skill_refs[0] ?? null;
    if (!skillId) {
      return { agentId: worker.id, callsign: worker.name, skillId: null, status: "unbound_no_skill", upstream: null };
    }
    const skill = byId.get(skillId);
    if (!skill) {
      return { agentId: worker.id, callsign: worker.name, skillId, status: "unbound_no_skill", upstream: null };
    }
    const upstream = skill.upstream && /^https:\/\//i.test(skill.upstream) ? skill.upstream : null;
    const ok = isGitHubBacked(upstream, policy);
    return {
      agentId: worker.id,
      callsign: worker.name,
      skillId,
      status: ok ? "bound" : "unbound_not_github",
      upstream,
    };
  });
}

export function boundAgentIds(bindings: AgentSkillBinding[]): Set<string> {
  return new Set(bindings.filter((binding) => binding.status === "bound").map((binding) => binding.agentId));
}

export function summarizeBindings(bindings: AgentSkillBinding[]): { total: number; bound: number; unbound: number } {
  return {
    total: bindings.length,
    bound: bindings.filter((binding) => binding.status === "bound").length,
    unbound: bindings.length - bindings.filter((binding) => binding.status === "bound").length,
  };
}

/** Human reason for an unbound agent, for the audit log and panels. */
export function bindingReason(binding: AgentSkillBinding): string {
  switch (binding.status) {
    case "bound":
      return "GitHub-backed skill";
    case "unbound_no_skill":
      return binding.skillId ? `skill ${binding.skillId} not in catalog` : "no skill declared";
    case "catalog_unavailable":
      return "skill catalog unavailable";
    case "unbound_not_github":
      return "skill not GitHub-backed";
  }
}
