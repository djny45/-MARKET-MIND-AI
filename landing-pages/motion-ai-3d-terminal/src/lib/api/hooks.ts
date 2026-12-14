"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { normalizeBars, normalizeHealth, normalizeQuotes, normalizeSkills } from "./adapters";
import { getJson, withEmpty } from "./rest";
import { ResearchSocket } from "./ws";
import type { FeedStatus, NormalizedBar, NormalizedHealth, NormalizedQuote, NormalizedSkill, PanelPayload } from "./types";

const WS_URL = process.env.NEXT_PUBLIC_WS_URL ?? "";
const POLL_MS = 5_000;

export function useLiveFeed() {
  const [status, setStatus] = useState<FeedStatus>({
    connected: false, reconnecting: false, stale: false, lastFrameAt: null,
    detail: WS_URL ? "Connecting" : "NEXT_PUBLIC_WS_URL not configured",
  });
  const [frames, setFrames] = useState<unknown[]>([]);
  useEffect(() => {
    if (!WS_URL) return;
    const socket = new ResearchSocket(
      WS_URL,
      (frame) => setFrames((prev) => [frame, ...prev].slice(0, 50)),
      setStatus,
    );
    socket.start();
    return () => socket.stop();
  }, []);
  return { status, frames };
}

export function useQuotes() {
  return useQuery<PanelPayload<NormalizedQuote[]>>({
    queryKey: ["normalized-quotes"],
    queryFn: async ({ signal }) => withEmpty(await getJson<unknown>("/api/five-market", signal), normalizeQuotes),
    refetchInterval: POLL_MS,
    staleTime: POLL_MS - 500,
  });
}

export function useBars(symbol: string, interval: string) {
  return useQuery<PanelPayload<NormalizedBar[]>>({
    queryKey: ["normalized-bars", symbol, interval],
    queryFn: async ({ signal }) => {
      const primary = withEmpty(await getJson<unknown>(`/api/research-bars?symbols=${encodeURIComponent(symbol)}&interval=${interval}`, signal), (data) => normalizeBars(data, symbol));
      if (primary.state === "ready") return primary;
      const direct = withEmpty(await getJson<unknown>(`/api/direct-bars?symbols=${encodeURIComponent(symbol)}&interval=${interval}`, signal), (data) => normalizeBars(data, symbol));
      return direct;
    },
    refetchInterval: POLL_MS,
    staleTime: POLL_MS - 500,
  });
}

export function useSkills() {
  return useQuery<PanelPayload<NormalizedSkill[]>>({
    queryKey: ["normalized-skills"],
    queryFn: async ({ signal }) => withEmpty(await getJson<unknown>("/api/skills", signal), normalizeSkills),
    refetchInterval: 30_000,
  });
}

export function useHealth() {
  return useQuery<PanelPayload<NormalizedHealth>>({
    queryKey: ["normalized-health"],
    queryFn: async ({ signal }) => getJson<unknown>("/api/health", signal).then((r) => ({
      ...r,
      data: r.state === "ready" ? normalizeHealth(r.data) : { ok: false, dataOrigin: null, database: null },
    })),
    refetchInterval: POLL_MS,
  });
}
