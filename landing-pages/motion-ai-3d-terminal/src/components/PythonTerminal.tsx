"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

type Skill = { id: string; name: string; description: string; category: string; status: "registered" | "planned" };
type RunResult = { ok: boolean; stdout?: string; stderr?: string; exitCode?: number | null; durationMs?: number; error?: string };

const STARTER = `# MARKET-MIND-AI Python Workspace
# Runs only after the operator enables the isolated runner.
# Network access and package installation are disabled by default.

from datetime import datetime, timezone

print("Python runtime test")
print("UTC:", datetime.now(timezone.utc).isoformat())

prices = [101.2, 102.4, 101.8, 103.1]
mean_price = sum(prices) / len(prices)
print("Sample mean:", round(mean_price, 4))
`;

export function PythonTerminal() {
  const [tab, setTab] = useState<"editor" | "skills">("editor");
  const [code, setCode] = useState(STARTER);
  const [result, setResult] = useState<RunResult | null>(null);
  const [running, setRunning] = useState(false);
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

  const run = useCallback(async () => {
    setRunning(true);
    setResult(null);
    try {
      const response = await fetch("/api/python/execute", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ code }),
      });
      const payload = (await response.json()) as RunResult;
      setResult(payload);
    } catch {
      setResult({ ok: false, error: "Python runner could not be reached. Check the isolated runner service configuration." });
    } finally {
      setRunning(false);
    }
  }, [code]);

  const lineCount = useMemo(() => code.split("\n").length, [code]);

  return (
    <section className="inst-panel min-h-[620px]" aria-label="Python IDE and skills workspace">
      <div className="inst-head">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inst-title mono">PYTHON WORKSPACE</span>
          <span className="asset-badge">RUNNER CONFIG REQUIRED</span>
          <span className="asset-badge">RESEARCH ONLY</span>
        </div>
        <span className="mono text-[9px] text-muted">SERVER EXECUTION · OPERATOR GATED</span>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line p-2">
        <div className="flex gap-1">
          <button type="button" className={`btn-prime mono ${tab === "editor" ? "active" : ""}`} aria-pressed={tab === "editor"} onClick={() => setTab("editor")}>PYTHON EDITOR</button>
          <button type="button" className={`btn-prime mono ${tab === "skills" ? "active" : ""}`} aria-pressed={tab === "skills"} onClick={() => setTab("skills")}>SKILLS REGISTRY ({skills.length})</button>
        </div>
        {tab === "editor" ? (
          <div className="flex items-center gap-2">
            <span className="mono text-[9px] text-muted">{lineCount} LINES · PYTHON 3.12</span>
            <button type="button" className="btn-prime mono" onClick={() => setCode(STARTER)}>RESET</button>
            <button type="button" className="btn-prime mono" disabled={running || !code.trim()} onClick={run}>{running ? "RUNNING…" : "▶ RUN SCRIPT"}</button>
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
              {!result && !running ? <p className="text-muted">Run a script to view its output. No simulated execution results are shown.</p> : null}
              {running ? <p className="text-aqua">Submitting to the isolated Python runner…</p> : null}
              {result?.stdout ? <pre className="whitespace-pre-wrap break-words text-emerald-300">{result.stdout}</pre> : null}
              {result?.stderr ? <pre className="mt-2 whitespace-pre-wrap break-words text-rose-300">{result.stderr}</pre> : null}
              {result?.error ? <p className="mt-2 whitespace-pre-wrap text-rose-300">{result.error}</p> : null}
              {result ? <p className="mt-3 border-t border-line pt-2 text-muted">EXIT: {result.exitCode ?? "—"} · {result.durationMs ?? "—"} ms · {result.ok ? "COMPLETED" : "FAILED"}</p> : null}
            </div>
            <div className="border-t border-line p-3">
              <p className="m-0 font-mono text-[9px] leading-relaxed text-muted">Security: execution is disabled until an operator enables it behind authenticated private access. When enabled, each run uses a disposable container with no network, a read-only root filesystem, dropped Linux capabilities, resource limits and a hard timeout. Third-party packages are not enabled.</p>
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
