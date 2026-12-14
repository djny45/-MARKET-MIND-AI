import { CRYPTO_SPECS, fetchDirectKlines } from "../../../../lib/directQuotes";
import type { NormalizedSignal } from "../../../../lib/api/types";

export const dynamic = "force-dynamic";

/**
 * Research signals derived from real Binance public daily klines.
 * These are descriptive research flags, not broker signals, not trade advice,
 * and not an execution path. The label is always visible in the UI.
 */
export async function GET() {
  const generatedAt = new Date().toISOString();
  const results = await Promise.all(CRYPTO_SPECS.map(async (spec, index) => {
    try {
      const bars = await fetchDirectKlines(spec.display, "1d", 30);
      if (bars.length < 6) return null;
      const closes = bars.map((bar) => bar.close);
      const last = closes[closes.length - 1];
      const past = closes[Math.max(0, closes.length - 6)];
      if (!Number.isFinite(last) || !past || past <= 0) return null;
      const momentumPct = ((last - past) / past) * 100;
      const direction: NormalizedSignal["direction"] =
        momentumPct > 0.5 ? "bullish" : momentumPct < -0.5 ? "bearish" : "neutral";
      const confidence = Math.min(0.95, Math.max(0.35, Math.abs(momentumPct) / 3));
      const rationale = `Public daily closes: ${past.toFixed(2)} -> ${last.toFixed(2)} over ${Math.min(5, closes.length - 1)} sessions (${momentumPct >= 0 ? "+" : ""}${momentumPct.toFixed(2)}%). Descriptive momentum flag, not a forecast.`;
      return {
        id: index + 1,
        symbol: spec.display,
        market: "crypto",
        direction,
        confidence: Number(confidence.toFixed(2)),
        timeframe: "1d",
        rationale,
        entry: last,
        // Observed recent range, NOT trade instructions.
        target: Math.max(...bars.slice(-10).map((bar) => bar.high)),
        stop: Math.min(...bars.slice(-10).map((bar) => bar.low)),
        createdAt: bars[bars.length - 1].timestamp,
        source: "binance-public-klines",
        label: "DERIVED · PUBLIC DATA",
      } satisfies NormalizedSignal;
    } catch {
      return null;
    }
  }));

  const signals = results.filter((item) => item !== null) as NormalizedSignal[];
  return Response.json(
    {
      signals,
      generated_at: generatedAt,
      source: "binance-public-klines",
      label: "DERIVED · PUBLIC DATA · RESEARCH ONLY",
      unavailable: signals.length === 0,
      reason: signals.length === 0 ? "Public kline derivation produced no records" : null,
    },
    { status: 200, headers: { "Cache-Control": "no-store" } },
  );
}
