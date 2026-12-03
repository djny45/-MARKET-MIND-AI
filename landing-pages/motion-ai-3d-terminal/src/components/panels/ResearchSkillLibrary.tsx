"use client";

import { useEffect, useMemo, useState } from "react";

type Skill = {
  id: string;
  description: string;
  path: string;
  available: boolean;
  mode: string;
  requires_external_tools?: boolean;
  broker_execution?: boolean;
  workflow_activation?: boolean;
  upstream?: string;
};

type SkillResponse = { count: number; skills: Skill[]; execution?: { paper_trading?: boolean; broker_execution?: boolean } };
type SkillDetail = { id?: string; content?: string; skill?: string; description?: string; mode?: string; [key: string]: unknown };

const label = (value: string) => value.replaceAll("_", " ").replaceAll("-", " ");

export function ResearchSkillLibrary() {
  const [data, setData] = useState<SkillResponse | null>(null);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<SkillDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/skills", { cache: "no-store", signal: controller.signal })
      .then(async (response) => {
        const payload = await response.json().catch(() => null);
        if (!response.ok || !payload || !Array.isArray(payload.skills)) {
          throw new Error(payload?.detail ?? `Skill catalog unavailable (${response.status})`);
        }
        setData(payload as SkillResponse);
      })
      .catch((cause) => {
        if (cause instanceof Error && cause.name === "AbortError") return;
        setError(cause instanceof Error ? cause.message : "Skill catalog unavailable");
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    fetch(`/api/skills/${encodeURIComponent(selected)}`, { cache: "no-store", signal: controller.signal })
      .then(async (response) => {
        const payload = await response.json().catch(() => null);
        if (!response.ok || !payload) throw new Error(payload?.detail ?? "Skill details unavailable");
        setDetail(payload as SkillDetail);
      })
      .catch((cause) => {
        if (cause instanceof Error && cause.name === "AbortError") return;
        setDetail({ error: cause instanceof Error ? cause.message : "Skill details unavailable" });
      })
      .finally(() => setDetailLoading(false));
    return () => controller.abort();
  }, [selected]);

  const filtered = useMemo(() => {
    const term = query.trim().toLowerCase();
    const skills = data?.skills ?? [];
    if (!term) return skills;
    return skills.filter((skill) =>
      [skill.id, skill.description, skill.mode, skill.path].some((value) => value?.toLowerCase().includes(term)),
    );
  }, [data, query]);

  return (
    <section className="panel space-y-3 rounded-xl border border-iris/20 p-3 sm:p-4" aria-label="Research skill library">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="font-mono text-[9px] tracking-[0.18em] text-iris uppercase">Open-source and internal playbooks</div>
          <h2 className="mt-1 font-mono text-sm tracking-[0.12em] text-ink uppercase">Research skill library</h2>
          <p className="mt-1 text-[10px] text-muted">Allowlisted metadata · view individual guidance · no script execution</p>
        </div>
        <div className="text-right font-mono text-[9px] text-muted">
          <div>{loading ? "INDEXING…" : `${data?.count ?? 0} REGISTERED SKILLS`}</div>
          <div className="mt-1">{filtered.length} matching</div>
        </div>
      </div>

      <label className="block">
        <span className="sr-only">Search research skills</span>
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search by skill, topic or research mode…"
          className="w-full rounded-md border border-line bg-carbon/70 px-3 py-2 font-mono text-[10px] text-ink outline-none placeholder:text-muted/60 focus:border-iris/60"
        />
      </label>

      {error ? (
        <div role="status" className="rounded-md border border-rose-400/30 bg-rose-400/5 p-3 font-mono text-[10px] text-rose-200">
          {error}
          {error.toLowerCase().includes("market_mind_api_url") ? (
            <p className="mt-2 text-[9px] leading-relaxed text-muted">
              Configure MARKET_MIND_API_URL in this Vercel project with the reachable FastAPI backend base URL, then redeploy. Do not use localhost on Vercel; keep API tokens server-side.
            </p>
          ) : null}
        </div>
      ) : null}

      {data?.execution ? (
        <div className="flex flex-wrap gap-3 border-y border-line/50 py-2 font-mono text-[9px] text-muted">
          <span>Paper trading: {data.execution.paper_trading ? "reported enabled" : "disabled"}</span>
          <span>Broker execution: {data.execution.broker_execution ? "reported enabled" : "disabled"}</span>
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div className="max-h-[420px] space-y-1 overflow-auto pr-1">
          {filtered.map((skill) => (
            <button
              key={skill.id}
              type="button"
              onClick={() => {
                setDetail(null);
                setDetailLoading(true);
                setSelected(skill.id);
              }}
              aria-pressed={selected === skill.id}
              className={`w-full rounded-md border p-2 text-left transition-colors ${selected === skill.id ? "border-iris/50 bg-iris/10" : "border-line/50 bg-carbon/30 hover:border-line-bright"}`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[10px] text-ink">{skill.id}</span>
                <span className="font-mono text-[8px] uppercase text-muted">{skill.available ? "available" : "missing"}</span>
              </div>
              <p className="mt-1 text-[9px] leading-relaxed text-muted">{skill.description}</p>
              <div className="mt-1 font-mono text-[8px] text-aqua/80">{label(skill.mode)}</div>
            </button>
          ))}
          {!loading && filtered.length === 0 ? <p className="p-3 text-center font-mono text-[9px] text-muted">No allowlisted skills match this search.</p> : null}
        </div>

        <div className="min-h-[180px] rounded-md border border-line/50 bg-carbon/30 p-3">
          {!selected ? (
            <p className="font-mono text-[9px] text-muted">Select an allowlisted skill to inspect its research guidance.</p>
          ) : detailLoading ? (
            <p className="font-mono text-[9px] text-muted">Loading skill detail…</p>
          ) : detail ? (
            <>
              <div className="mb-2 font-mono text-[10px] tracking-[0.1em] text-iris uppercase">{selected}</div>
              <pre className="max-h-[360px] overflow-auto whitespace-pre-wrap break-words text-[9px] leading-relaxed text-ink/80">
                {typeof detail.content === "string"
                  ? detail.content
                  : typeof detail.skill === "string"
                    ? detail.skill
                    : typeof detail.description === "string"
                      ? detail.description
                      : JSON.stringify(detail, null, 2)}
              </pre>
            </>
          ) : null}
        </div>
      </div>

      <p className="text-[8px] leading-relaxed text-muted">
        Only backend-allowlisted skill IDs can be opened. Vendored upstream text is treated as untrusted reference data; third-party scripts, provider credentials and broker interfaces are not exposed or run by this panel.
      </p>
    </section>
  );
}
