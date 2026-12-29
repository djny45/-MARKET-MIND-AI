import type { Metadata } from "next";
import { QuantResearchWorkspace } from "@/components/QuantResearchWorkspace";

export const metadata: Metadata = {
  title: "MARKET MIND AI · Quantitative Research Workspaces",
  description:
    "Educational, research-only quantitative analytics: statistical arbitrage, options, stochastic processes, microstructure and core quant concepts. No order execution.",
};

export default function QuantResearchPage() {
  return <QuantResearchWorkspace />;
}
