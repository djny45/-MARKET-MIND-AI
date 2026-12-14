"use client";

import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { normalizeBars, normalizeHealth, normalizeQuotes, normalizeSkills, normalizeWsFrame } from "./adapters";
import { getJson, withEmpty } from "./rest";
import { DEFAULT_WS_URL, ResearchSocket } from "../ws";
import type { WsFrame } from "../ws";
import type { FeedStatus, NormalizedBar, NormalizedHealth, NormalizedMicrostructure, NormalizedQuote, NormalizedSignal, NormalizedSkill, PanelPayload } from "./types";

// Operators may override at build time. Keyless Binance public WS is the
// zero-config default so the live site is never stuck in "OFFLINE".
const WS_URL = process.env.NEXT_PUBLIC_WS_URL || DEFAULT_WS_URL;
const POLL_MS = 5_000;

export function useLiveFeed() {
  const [status, setStatus] = useState<FeedStatus>({
    connected: false,
    reconnecting: true,
    stale: false,
    lastFrameAt: null,
    detail: "Connecting",
  });
  const [frames, setFrames] = useState<WsFrame[]>([]);

  useEffect(() => {
    const socket = new ResearchSocket(WS_URL, (frame) => {
      setFrames((prev) => [frame, ...prev].slice(0, 50));
    }, setStatus);
    socket.start();
    return () => socket.stop();
  }, []);

  const quotes = useMemo<NormalizedQuote[]>(() => {
    const bySymbol = new Map<string, NormalizedQuote>();
    for (const frame of frames) {
      const quote = normalizeWsFrame(frame);
      if (quote) bySymbol.set(quote.symbol, quote);
    }
    return [...bySymbol.values()];
  }, [frames]);

  return { status, frames, quotes };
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
      const primary = withEmpty(
        await getJson<unknown>(`/api/research-bars?symbols=${encodeURIComponent(symbol)}&interval=${interval}`, signal),
        (data) => normalizeBars(data, symbol),
      );
      if (primary.state === "ready") return primary;
      const direct = withEmpty(
        await getJson<unknown>(`/api/direct-bars?symbols=${encodeURIComponent(symbol)}&interval=${interval}`, signal),
        (data) => normalizeBars(data, symbol),
      );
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

/** L2 order book + Time & Sales from the public Binance REST bridge. */
export function useMicrostructure(symbol: string) {
  return useQuery<PanelPayload<NormalizedMicrostructure>>({
    queryKey: ["microstructure", symbol],
    queryFn: async ({ signal }) => {
      const result = await getJson<unknown>(`/api/microstructure?symbol=${encodeURIComponent(symbol)}`, signal);
      if (result.state !== "ready") {
        return {
          state: result.state,
          data: { symbol, bids: [], asks: [], trades: [], spread: null, mid: null, source: "binance-public-l2" },
          detail: result.detail,
          updatedAt: result.updatedAt,
        };
      }
      const data = result.data as NormalizedMicrostructure & { available?: boolean };
      return {
        state: data.available && (data.bids?.length || data.trades?.length) ? "ready" : "empty",
        data,
        detail: data.detail ?? null,
        updatedAt: result.updatedAt,
      };
    },
    refetchInterval: POLL_MS,
    staleTime: POLL_MS - 500,
  });
}

/** Research signals derived from real public klines (no broker, no execution). */
export function useDerivedSignals() {
  return useQuery<PanelPayload<NormalizedSignal[]>>({
    queryKey: ["derived-signals"],
    queryFn: async ({ signal }) => withEmpty(
      await getJson<unknown>("/api/signals/live", signal),
      (data) => {
        const rows = (data as { signals?: unknown })?.signals;
        return Array.isArray(rows) ? rows as NormalizedSignal[] : [];
      },
    ),
    refetchInterval: POLL_MS,
    staleTime: POLL_MS - 500,
  });
}
