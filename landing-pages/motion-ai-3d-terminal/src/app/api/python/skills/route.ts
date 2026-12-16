import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

const skills = [
  { id: "python-language-basics", name: "Python Language Basics", category: "PROGRAMMING", status: "registered" as const, description: "Practice variables, functions, collections, loops, comprehensions and standard-library modules using small offline exercises." },
  { id: "python-data-validation", name: "Data Validation", category: "DATA ENGINEERING", status: "registered" as const, description: "Validate structured inputs, required fields, null values, duplicate rows and numeric constraints using local sample data." },
  { id: "python-csv-processing", name: "CSV Processing", category: "DATA ENGINEERING", status: "planned" as const, description: "Read, validate, transform and summarize local CSV files when controlled file import is implemented." },
  { id: "python-unit-testing", name: "Unit Testing", category: "SOFTWARE QUALITY", status: "planned" as const, description: "Write deterministic tests, check edge cases and practice test-driven development with Python's standard unittest library." },
  { id: "python-algorithm-practice", name: "Algorithm Practice", category: "COMPUTER SCIENCE", status: "planned" as const, description: "Explore sorting, searching, recursion, complexity and data structures with bounded offline examples." },
  { id: "python-skill-authoring", name: "SKILL.md Authoring", category: "AI DEVELOPMENT", status: "planned" as const, description: "Create, validate and version reusable learning skill definitions. Registry entries are not executable agent instructions." },
];

export async function GET() {
  return NextResponse.json({ skills, count: skills.length, source: "built-in-registry", executionConnected: false }, {
    headers: { "cache-control": "no-store" },
  });
}
