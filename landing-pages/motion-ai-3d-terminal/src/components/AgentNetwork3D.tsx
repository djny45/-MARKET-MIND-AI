"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  build3DNetworkLayout,
  filterNetworkNodes,
  parseAgentMapPayload,
  pickNodeAtPoint,
  projectNodes3D,
  type AgentMapResponse,
  type PositionedAgentNode,
} from "@/lib/agentNetwork3d";

const STATUS_COLOR: Record<string, string> = {
  completed_with_llm: "#10b981",
  live: "#10b981",
  researching: "#38bdf8",
  analyzing: "#60a5fa",
  running: "#38bdf8",
  idle: "#f59e0b",
  awaiting_approval: "#eab308",
  failed: "#f43f5e",
  failed_offline: "#f43f5e",
  unavailable: "#64748b",
};

function nodeColor(status: string): string {
  return STATUS_COLOR[status.toLowerCase()] ?? "#94a3b8";
}

export function AgentNetwork3D({ onOpenAgent }: { onOpenAgent: (agentNumericId: number) => void }) {
  const [mapData, setMapData] = useState<AgentMapResponse | null>(null);
  const [focusFilter, setFocusFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [hovered, setHovered] = useState<PositionedAgentNode | null>(null);
  const [selected, setSelected] = useState<PositionedAgentNode | null>(null);
  const [accessibleListMode, setAccessibleListMode] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(() =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
      : false,
  );

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const cameraRef = useRef({ yaw: 0.45, pitch: 0.28, zoom: 1.0 });
  const dragRef = useRef<{ active: boolean; x: number; y: number }>({ active: false, x: 0, y: 0 });
  const projectedRef = useRef<ReturnType<typeof projectNodes3D>>([]);

  useEffect(() => {
    const mq =
      typeof window !== "undefined" && typeof window.matchMedia === "function"
        ? window.matchMedia("(prefers-reduced-motion: reduce)")
        : null;
    const onMotionChange = (ev: MediaQueryListEvent) => setReducedMotion(ev.matches);
    mq?.addEventListener("change", onMotionChange);
    const controller = new AbortController();
    fetch("/api/agent-map", { signal: controller.signal, cache: "no-store" })
      .then((res) => (res.ok ? res.json() : null))
      .then((raw) => setMapData(parseAgentMapPayload(raw)))
      .catch(() => {
        if (!controller.signal.aborted) setMapData(parseAgentMapPayload(null));
      });
    return () => {
      mq?.removeEventListener("change", onMotionChange);
      controller.abort();
    };
  }, []);

  const layout = useMemo(
    () => build3DNetworkLayout(mapData?.nodes ?? [], mapData?.edges ?? []),
    [mapData],
  );

  const departments = useMemo(
    () => ["all", ...Array.from(new Set(layout.nodes.map((n) => n.department))).sort()],
    [layout.nodes],
  );

  const visibleNodes = useMemo(
    () => filterNetworkNodes(layout.nodes, { focus: focusFilter, query }),
    [layout.nodes, focusFilter, query],
  );

  useEffect(() => {
    if (accessibleListMode) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let rafId = 0;
    const render = () => {
      const dpr = typeof window !== "undefined" ? Math.min(2, window.devicePixelRatio || 1) : 1;
      const width = canvas.clientWidth || 360;
      const height = canvas.clientHeight || 240;
      if (canvas.width !== Math.floor(width * dpr) || canvas.height !== Math.floor(height * dpr)) {
        canvas.width = Math.floor(width * dpr);
        canvas.height = Math.floor(height * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      // Crisp, dark, zero-blur, zero-fog background
      ctx.fillStyle = "#090b10";
      ctx.fillRect(0, 0, width, height);

      if (!reducedMotion && !dragRef.current.active) {
        cameraRef.current.yaw += 0.0022;
      }

      const projected = projectNodes3D(visibleNodes, cameraRef.current, { width, height });
      projectedRef.current = projected;

      // Render explicit backend-defined edges only (zero invented links)
      if (layout.edges.length > 0) {
        const byId = new Map(projected.map((p) => [p.node.id, p]));
        ctx.strokeStyle = "rgba(148, 163, 184, 0.25)";
        ctx.lineWidth = 0.8;
        for (const edge of layout.edges) {
          const a = byId.get(edge.source);
          const b = byId.get(edge.target);
          if (!a || !b) continue;
          ctx.beginPath();
          ctx.moveTo(a.sx, a.sy);
          ctx.lineTo(b.sx, b.sy);
          ctx.stroke();
        }
      }

      for (const item of projected) {
        const isSel = selected?.id === item.node.id;
        const isHov = hovered?.id === item.node.id;
        ctx.beginPath();
        ctx.arc(item.sx, item.sy, isSel ? item.radius + 2 : isHov ? item.radius + 1.2 : item.radius, 0, Math.PI * 2);
        ctx.fillStyle = nodeColor(item.node.status);
        ctx.fill();
        if (isSel || isHov) {
          ctx.strokeStyle = "#f8fafc";
          ctx.lineWidth = 1.2;
          ctx.stroke();
        }
      }

      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(render);
      }
    };

    render();
    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [visibleNodes, layout.edges, hovered, selected, accessibleListMode, reducedMotion]);

  const provenance = mapData?.provenance ?? "unavailable";
  const provColor =
    provenance === "live" ? "#10b981" : provenance === "database-simulated" ? "#f59e0b" : "#94a3b8";

  return (
    <section
      aria-label="3D 550-Agent Finance Network"
      className="rounded-sm border border-line bg-panel p-2.5 font-mono text-[10px]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/70 pb-1.5">
        <div>
          <div className="text-[10px] font-semibold tracking-wider text-ink uppercase">
            3D 550-Agent Network
          </div>
          <div className="text-[8.5px] text-muted">
            {mapData?.rosterCount ?? 0}/550 stable IDs ·{" "}
            <span style={{ color: provColor }}>{provenance.toUpperCase()}</span>
            {mapData?.retrievedAt ? ` · ${mapData.retrievedAt.slice(11, 19)}Z` : ""}
          </div>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setAccessibleListMode((v) => !v)}
            className="rounded-sm border border-line px-1.5 py-0.5 text-[8.5px] text-muted hover:text-ink"
          >
            {accessibleListMode ? "3D view" : "directory list"}
          </button>
        </div>
      </div>

      {mapData && !mapData.completeRoster ? (
        <div role="status" className="mt-1.5 rounded-sm border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-[8.5px] text-amber-300">
          Incomplete roster ({mapData.rosterCount}/550): {mapData.reason ?? "unavailable"}
        </div>
      ) : null}

      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <select
          aria-label="Filter agents by desk"
          value={focusFilter}
          onChange={(e) => setFocusFilter(e.target.value)}
          className="rounded-sm border border-line bg-black/40 px-1.5 py-0.5 text-[9px] text-ink"
        >
          {departments.slice(0, 20).map((d) => (
            <option key={d} value={d}>
              {d === "all" ? "All desks" : d}
            </option>
          ))}
        </select>
        <input
          type="search"
          aria-label="Search agent ID or specialty"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="worker_001..."
          className="min-w-0 flex-1 rounded-sm border border-line bg-black/40 px-1.5 py-0.5 text-[9px] text-ink placeholder:text-muted/60"
        />
        <span className="text-[8.5px] text-muted">{visibleNodes.length} shown</span>
      </div>

      {accessibleListMode ? (
        <ul
          aria-label="Accessible 550-agent directory"
          className="mt-2 max-h-[220px] space-y-1 overflow-y-auto pr-1"
        >
          {visibleNodes.slice(0, 100).map((node) => (
            <li key={node.id}>
              <button
                type="button"
                onClick={() => {
                  setSelected(node);
                  onOpenAgent(node.numericId);
                }}
                className="flex w-full items-center justify-between rounded-sm border border-line/60 bg-black/25 px-2 py-1 text-left hover:border-iris/50"
              >
                <span className="truncate text-ink">
                  {node.id} · {node.name}
                </span>
                <span style={{ color: nodeColor(node.status) }}>{node.status}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <div className="relative mt-2">
          <canvas
            ref={canvasRef}
            className="h-[220px] w-full cursor-grab rounded-sm border border-line/70 active:cursor-grabbing"
            onPointerDown={(e) => {
              dragRef.current = { active: true, x: e.clientX, y: e.clientY };
            }}
            onPointerUp={() => {
              dragRef.current.active = false;
            }}
            onPointerLeave={() => {
              dragRef.current.active = false;
              setHovered(null);
            }}
            onPointerMove={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              if (dragRef.current.active) {
                cameraRef.current.yaw += (e.clientX - dragRef.current.x) * 0.008;
                cameraRef.current.pitch = Math.max(
                  -1.2,
                  Math.min(1.2, cameraRef.current.pitch + (e.clientY - dragRef.current.y) * 0.008),
                );
                dragRef.current.x = e.clientX;
                dragRef.current.y = e.clientY;
                return;
              }
              setHovered(pickNodeAtPoint(projectedRef.current, e.clientX - rect.left, e.clientY - rect.top));
            }}
            onClick={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              const hit = pickNodeAtPoint(projectedRef.current, e.clientX - rect.left, e.clientY - rect.top);
              if (hit) {
                setSelected(hit);
                onOpenAgent(hit.numericId);
              }
            }}
          />
          {hovered ? (
            <div className="pointer-events-none absolute bottom-1.5 left-1.5 rounded-sm border border-line bg-black/90 px-2 py-1 text-[8.5px] text-ink">
              <div className="font-semibold">{hovered.id} · {hovered.name}</div>
              <div className="text-muted">{hovered.department} · {hovered.status}</div>
            </div>
          ) : null}
        </div>
      )}

      {selected ? (
        <div className="mt-1.5 flex items-center justify-between rounded-sm border border-line/70 bg-black/30 px-2 py-1 text-[8.5px]">
          <span className="truncate text-ink">
            Selected: <strong>{selected.id}</strong> ({selected.department}) · {selected.status}
          </span>
          <button
            type="button"
            onClick={() => onOpenAgent(selected.numericId)}
            className="ml-2 shrink-0 text-iris hover:underline"
          >
            inspect →
          </button>
        </div>
      ) : null}

      <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[8px] text-muted">
        <span><span className="inline-block h-1.5 w-1.5 rounded-full bg-emerald-500" /> live/llm</span>
        <span><span className="inline-block h-1.5 w-1.5 rounded-full bg-amber-500" /> idle</span>
        <span><span className="inline-block h-1.5 w-1.5 rounded-full bg-rose-500" /> failed</span>
        <span><span className="inline-block h-1.5 w-1.5 rounded-full bg-slate-500" /> unavailable</span>
        <span className="ml-auto">research-only</span>
      </div>
    </section>
  );
}
