"""Unified research skill registry and per-task playbook router.

Loads skill metadata (names, descriptions, bounded non-secret excerpts) from:
1. Owner's workflow skills in MARKET_MIND_WORKFLOWS_DIR
   (default /home/box/agent-data/workflows/*/SKILL.md when present).
2. Repository playbooks via app.skill_catalog.list_skills().

Safety invariants:
- Broker/order-execution skills (such as trader-broker) are strictly excluded.
- Secret-like lines (API keys, tokens, passwords, private keys) are never copied.
- Only the top relevant skill(s) for a given brief and department are returned
  and injected into a worker's task payload (never dumping the full catalog).
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from . import skill_catalog

DEFAULT_WORKFLOWS_DIR = Path("/home/box/agent-data/workflows")
EXCLUDED_SKILLS = frozenset({"trader-broker", "broker", "order-executor"})
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "when", "user",
    "use", "asks", "about", "what", "are", "you", "your", "only", "data", "using",
    "before", "after", "have", "has", "will", "not", "all", "can", "how", "more",
    "than", "each", "any", "its", "their", "them", "they", "over", "under",
})
_SECRET_PATTERN = re.compile(
    r"(api[_-]?key|secret|password|bearers+[a-z0-9._-]{12,}|sk-[a-z0-9]{16,}|ghp_[a-z0-9]{16,}|BEGINs+PRIVATEs+KEY)",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[a-z0-9][a-z0-9_-]{1,}")

# Department-to-skill hints to improve routing precision without dumping all skills.
_DEPARTMENT_SKILL_HINTS: dict[str, tuple[str, ...]] = {
    "technical_analysis": ("trader-scanner", "trader-entry", "trader-exit", "trader-timemachine"),
    "market_structure": ("trader-scanner", "tredye-market-structure-research"),
    "volume_liquidity": ("trader-scanner", "tredye-market-structure-research"),
    "volatility": ("trader-risk", "trader-timemachine", "quant-research-evaluation"),
    "quantitative_research": ("quant-research-evaluation", "qlib-research", "trader-timemachine"),
    "cross_asset": ("trader-analyst", "trader-news", "market-data-yahoo"),
    "equities_fundamentals": ("trader-analyst", "trader-pelosi"),
    "macroeconomics": ("trader-news", "trader-analyst"),
    "foreign_exchange": ("trader-news", "market-data-yahoo"),
    "commodities": ("trader-news", "market-data-yahoo"),
    "fixed_income": ("trader-news", "trader-analyst"),
    "crypto_markets": ("trader-scanner", "trader-news"),
    "news_intelligence": ("trader-news", "social-research"),
    "event_analysis": ("trader-news", "trader-analyst", "trader-pelosi"),
    "portfolio_analytics": ("trader-risk", "trader-budget", "quant-research-evaluation"),
    "data_quality": ("trader-risk", "rea-ci-tests-audit", "market-data-yahoo", "market-data-stooq"),
    "risk_analytics": ("trader-risk", "trader-budget"),
    "pattern_recognition": ("trader-scanner", "trader-timemachine"),
    "research_validation": ("quant-research-evaluation", "rea-ci-tests-audit", "code-review-and-quality"),
    "market_regimes": ("trader-timemachine", "trader-news", "quant-research-evaluation"),
}


def _tokenize(text: str) -> set[str]:
    tokens = {
        tok.lower()
        for tok in _WORD_RE.findall(text or "")
        if len(tok) >= 3 and tok.lower() not in _STOPWORDS
    }
    expanded: set[str] = set()
    for tok in tokens:
        expanded.add(tok)
        if "-" in tok or "_" in tok:
            for part in re.split(r"[-_]+", tok):
                if len(part) >= 3 and part not in _STOPWORDS:
                    expanded.add(part)
    return expanded


def _sanitize_text(text: str, max_chars: int = 400) -> str:
    safe_lines = []
    for line in (text or "").splitlines():
        if _SECRET_PATTERN.search(line):
            continue
        stripped = line.strip()
        if stripped:
            safe_lines.append(stripped)
    joined = " ".join(safe_lines)
    return joined[:max_chars].strip()


def _parse_skill_frontmatter(path: Path) -> tuple[str, str] | None:
    """Parse name and description from a SKILL.md YAML frontmatter block."""
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")[:8192]
    except OSError:
        return None
    if not raw.startswith("---"):
        return path.parent.name, _sanitize_text(raw, 280)

    parts = raw.split("---", 2)
    if len(parts) < 3:
        return path.parent.name, _sanitize_text(raw, 280)

    fm = parts[1]
    name = path.parent.name
    desc_lines: list[str] = []
    in_desc = False
    for line in fm.splitlines():
        if re.match(r"^names*:", line):
            in_desc = False
            val = line.split(":", 1)[1].strip().strip('"').strip("'")
            if val:
                name = val
        elif re.match(r"^descriptions*:", line):
            val = line.split(":", 1)[1].strip()
            if val in {">-", ">", "|", "|-"}:
                in_desc = True
            else:
                in_desc = False
                desc_lines.append(val.strip('"').strip("'"))
        elif in_desc:
            if line.startswith("  ") or line.startswith("	") or not line.strip():
                if line.strip():
                    desc_lines.append(line.strip())
            else:
                in_desc = False

    description = _sanitize_text(" ".join(desc_lines), 360)
    if not description:
        description = _sanitize_text(parts[2], 240)
    return name, description


def discover_skill_registry(
    *,
    workflows_dir: Path | None = None,
    include_repo_playbooks: bool = True,
) -> list[dict[str, Any]]:
    """Build a unified, non-secret skill registry from owner workflows + repo playbooks."""
    by_id: dict[str, dict[str, Any]] = {}

    if include_repo_playbooks:
        try:
            repo_skills = skill_catalog.list_skills()
        except Exception:
            repo_skills = []
        for item in repo_skills:
            sid = str(item.get("id") or "").strip()
            if not sid or sid.lower() in EXCLUDED_SKILLS:
                continue
            desc = _sanitize_text(str(item.get("description") or ""), 360)
            by_id[sid] = {
                "id": sid,
                "name": str(item.get("name") or sid),
                "description": desc,
                "source": "repo_playbook",
                "category": str(item.get("category") or "research"),
                "broker_execution": False,
            }

    wdir = workflows_dir
    if wdir is None:
        env_dir = os.getenv("MARKET_MIND_WORKFLOWS_DIR", "").strip()
        wdir = Path(env_dir) if env_dir else DEFAULT_WORKFLOWS_DIR

    if wdir.exists() and wdir.is_dir():
        for skill_md in sorted(wdir.glob("*/SKILL.md")):
            parsed = _parse_skill_frontmatter(skill_md)
            if not parsed:
                continue
            name, desc = parsed
            sid = name.strip() or skill_md.parent.name
            if sid.lower() in EXCLUDED_SKILLS or skill_md.parent.name.lower() in EXCLUDED_SKILLS:
                continue
            if sid not in by_id:
                by_id[sid] = {
                    "id": sid,
                    "name": sid,
                    "description": desc,
                    "source": "owner_workflow",
                    "category": "owner_workflow",
                    "broker_execution": False,
                }
            else:
                # Merge richer description from owner workflow if repo entry was terse
                if len(desc) > len(by_id[sid]["description"]):
                    by_id[sid]["description"] = desc
                by_id[sid]["source"] = "owner_workflow+repo_playbook"

    return sorted(by_id.values(), key=lambda x: x["id"])


def route_skills_for_task(
    brief: str,
    department: str = "",
    specialty: str = "",
    *,
    max_skills: int = 3,
    workflows_dir: Path | None = None,
    include_repo_playbooks: bool = True,
) -> dict[str, Any]:
    """Select only the most relevant skills for a task via deterministic keyword matching."""
    if not isinstance(max_skills, int) or isinstance(max_skills, bool) or not 1 <= max_skills <= 5:
        raise ValueError("max_skills must be an integer between 1 and 5")

    registry = discover_skill_registry(
        workflows_dir=workflows_dir,
        include_repo_playbooks=include_repo_playbooks,
    )
    brief_tokens = _tokenize(brief)
    context_tokens = _tokenize(f"{department} {specialty}")
    dept_hints = set(_DEPARTMENT_SKILL_HINTS.get(department.strip().lower(), ()))

    scored: list[tuple[float, dict[str, Any], list[str]]] = []
    for entry in registry:
        sid = entry["id"]
        skill_tokens = _tokenize(f"{sid} {entry['name']} {entry['description']}")
        brief_overlap = sorted(brief_tokens & skill_tokens)
        ctx_overlap = sorted(context_tokens & skill_tokens)
        score = len(brief_overlap) * 2.0 + len(ctx_overlap) * 0.75
        if sid in dept_hints:
            score += 2.5
        if score > 0:
            scored.append((round(score, 2), entry, brief_overlap[:6]))

    scored.sort(key=lambda item: (-item[0], item[1]["id"]))
    selected = [
        {
            "id": entry["id"],
            "name": entry["name"],
            "source": entry["source"],
            "description": entry["description"],
            "match_score": score,
            "matched_keywords": matched,
        }
        for score, entry, matched in scored[:max_skills]
    ]

    return {
        "registry_size": len(registry),
        "selected_count": len(selected),
        "selected_skill_ids": [s["id"] for s in selected],
        "selected_skills": selected,
        "routing_mode": "deterministic_keyword_and_department_match",
        "broker_skills_excluded": sorted(EXCLUDED_SKILLS),
    }
