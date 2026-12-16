import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

const skills = [
  { id: "python-data-validation", name: "Data Validation", category: "DATA ENGINEERING", status: "registered" as const, description: "Validate tabular inputs, required fields, null rates, duplicate rows and basic numeric constraints. This is a registry capability definition; execution through agent workflows is not yet connected." },
  { id: "python-market-research", name: "Market Research Utilities", category: "MARKET RESEARCH", status: "planned" as const, description: "Structure provider-sourced market observations, timestamps and provenance for research reports. Does not generate or invent market prices." },
  { id: "python-pandas-analysis", name: "Tabular Analysis", category: "DATA SCIENCE", status: "planned" as const, description: "Analyze CSV and tabular datasets with approved data-science dependencies once package provisioning is implemented." },
  { id: "python-backtest-audit", name: "Historical Research Audit", category: "QUANT RESEARCH", status: "planned" as const, description: "Audit historical datasets and research assumptions. Historical outputs must retain source provenance and must not be represented as live results." },
  { id: "python-skill-authoring", name: "SKILL.md Authoring", category: "AGENT DEVELOPMENT", status: "planned" as const, description: "Create, validate, version and assign skill definitions to approved agent profiles." },
];

export async function GET() {
  return NextResponse.json({ skills, count: skills.length, source: "built-in-registry", executionConnected: false }, {
    headers: { "cache-control": "no-store" },
  });
}
