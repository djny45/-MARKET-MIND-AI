"use client";

import { useEffect, useMemo, useState } from "react";

type Skill = { id: string; name: string; description: string; category: string; status: "registered" | "planned" };

const STARTER = `# Python Learning Workspace
# Offline practice: no network access or third-party packages.

def squares(limit):
    return [number * number for number in range(limit)]

print("Hello from Python")
print("Squares:", squares(8))
`;

export function PythonTerminal() {
  const [tab, setTab] = useState<"editor" | "skills">("editor");
  const [code, setCode] = useState(STARTER);
  const [skills, setSkills] = useState<Skill[]>([]);
  const [skillError, setSkillError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/python/skills", { signal: controller.signal, cache: "no-store" })
      .then(async (response) => {
        if (!response.ok) throw new Error("Skill registry unavailable");
        return response.json() as Promise<{ skills: Skill[] }>;
      })
      .then((payload) => setSkills(payload.skills))
      .catch((error: Error) => { if (error.name !== "AbortError") setSkillError(error.message); });
    return () => controller.abort();
  }, []);

  const lineCount = useMemo(() => code.split("\n").length, [code]);

  return (
    <section className="inst-panel min-h-[620px]" aria-label="Python IDE and skills workspace">
      <div className="inst-head">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inst-title mono">PYTHON LEARNING WORKSPACE</span>
          <span className="asset-badge">RUNNER CONFIG REQUIRED</span>
          <span className="asset-badge">OFFLINE PRACTICE</span>
        </div>
        <span className="mono text-[9px] text-muted">NETWORK DISABLED · OPERATOR GATED</span>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line p-2">
        <div className="flex gap-1">
          <button type="button" className={`btn-prime mono ${tab === "editor" ? "active" : ""}`} aria-pressed={tab === "editor"} onClick={() => setTab("editor")}>PYTHON EDITOR</button>
          <button type="button" className={`btn-prime mono ${tab === "skills" ? "active" : ""}`} aria-pressed={tab === "skills"} onClick={() => setTab("skills")}>LEARNING SKILLS ({skills.length})</button>
        </div>
        {tab === "editor" ? (
          <div className="flex items-center gap-2">
            <span className="mono text-[9px] text-muted">{lineCount} LINES · PYTHON 3.12</span>
            <button type="button" className="btn-prime mono" onClick={() => setCode(STARTER)}>RESET</button>
            <button type="button" className="btn-prime mono" disabled aria-disabled="true" title="Execution is disabled in this preview">EXECUTION DISABLED</button>
          </div>
        ) : null}
      </div>

      {tab === "editor" ? (
        <div className="grid min-h-[510px] grid-cols-1 gap-0 xl:grid-cols-[minmax(0,1.35fr)_minmax(280px,.65fr)]">
          <div className="flex min-h-[420px] flex-col border-b border-line xl:border-b-0 xl:border-r">
            <div className="flex items-center justify-between border-b border-line bg-carbon px-3 py-2">
              <span className="mono text-[10px] text-ink">workspace/main.py</span>
              <span className="mono text-[9px] text-muted">EDITOR · BASIC TEXT MODE</span>
            </div>
            <textarea
              aria-label="Python source code"
              spellCheck={false}
              value={code}
              onChange={(event) => setCode(event.target.value)}
              className="min-h-[420px] w-full flex-1 resize-y bg-[#070a0f] p-4 font-mono text-[12px] leading-6 text-slate-200 outline-none focus:ring-1 focus:ring-aqua"
            />
            <div className="border-t border-line px-3 py-2 font-mono text-[9px] text-muted">
              Unsaved browser editor · standard library only · max 20 KB per run
            </div>
          </div>
          <div className="flex min-h-[420px] flex-col">
            <div className="border-b border-line bg-carbon px-3 py-2 font-mono text-[10px] text-ink">EXECUTION CONSOLE</div>
            <div className="flex-1 overflow-auto bg-[#05070a] p-3 font-mono text-[11px]">
              <p className="text-amber-300">Execution is disabled in this preview.</p>
              <p className="mt-2 text-muted">Use this editor to read, write and practice Python code. Script execution is not available.</p>
              <p className="mt-2 text-muted">No simulated output is displayed.</p>
            </div>
            <div className="border-t border-line p-3">
              <p className="m-0 font-mono text-[9px] leading-relaxed text-muted">Security: script execution is disabled. This preview does not submit code to a runner. Any future activation requires authenticated private access, edge rate limiting and a separately hardened runner host.</p>
            </div>
          </div>
        </div>
      ) : (
        <div className="grid gap-3 p-3 md:grid-cols-2">
          {skillError ? <p className="font-mono text-xs text-amber-300">{skillError}</p> : null}
          {skills.map((skill) => (
            <article key={skill.id} className="rounded border border-line bg-carbon p-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="m-0 font-mono text-xs font-bold text-ink">{skill.name}</h3>
                <span className="asset-badge">{skill.status.toUpperCase()}</span>
              </div>
              <p className="my-2 text-xs leading-relaxed text-muted">{skill.description}</p>
              <div className="font-mono text-[9px] uppercase tracking-wider text-aqua">{skill.category} · {skill.id}</div>
            </article>
          ))}
          <div className="rounded border border-dashed border-line-bright p-3 md:col-span-2">
            <h3 className="m-0 font-mono text-xs font-bold text-ink">SKILL AUTHORING</h3>
            <p className="mb-0 mt-2 text-xs leading-relaxed text-muted">SKILL.md import, validation, versioning, approval workflow and agent assignment remain in development. Registry entries are capability definitions, not claims that the skills are already executable.</p>
          </div>
        </div>
      )}
    </section>
  );
}
