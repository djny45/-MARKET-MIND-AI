"""Allowlisted research playbook catalog; execution/broker skills are excluded."""
from pathlib import Path

from app.research_skill_pack import list_pack_skills, load_pack_skill

_SOURCE_ROOT = Path(__file__).resolve().parents[2]
# In the container image the allowlisted skill playbooks live under /app/.agents.
REPO_ROOT = (
    _SOURCE_ROOT if (_SOURCE_ROOT / ".agents" / "skills").is_dir()
    else Path(__file__).resolve().parents[1]
)
SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "day-trader-skill"
REA_SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "rea"
STAGESHOW_SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "stageshow"
MARKET_DATA_SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "market-data-yahoo"
STOOQ_SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "market-data-stooq"
QUANT_RESEARCH_SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "quant-research-evaluation"
QLIB_SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "qlib-research"
SOCIAL_RESEARCH_SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "social-research"
N8N_SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "n8n-workflow-check"
AUTOHEDGE_SKILL_ROOT = REPO_ROOT / ".agents" / "skills"
FREQTRADE_SKILL_ROOT = REPO_ROOT / ".agents" / "skills"
TREDYE_SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "tredye-market-structure-research"

SKILL_DESCRIPTIONS = {
    "trader-alerts": "Alert interpretation and notification research.",
    "trader-analyst": "Company and market fundamental research.",
    "trader-budget": "Research budget and resource planning.",
    "trader-entry": "Paper-only scenario entry criteria.",
    "trader-exit": "Paper-only scenario exit criteria.",
    "trader-news": "News and event context analysis.",
    "trader-pelosi": "Public-disclosure tracking and source verification.",
    "trader-risk": "Risk measurement and scenario controls.",
    "trader-scanner": "Market and instrument screening.",
    "trader-timemachine": "Historical and time-series research.",
}

REA_SKILL_DESCRIPTIONS = {
    "reverse-engineer-anything": "Evidence-led analysis of user-supplied applications, packages, and binaries.",
    "rea-analysis-optimization": "Optimize analysis workflows while preserving correctness and evidence.",
    "rea-ci-tests-audit": "Audit CI and tests for false passes, fixture drift, and missing regression coverage.",
    "rea-tool-design": "Design investigation tools, interfaces, provider contracts, and evidence semantics.",
}

MARKET_DATA_SKILL_DESCRIPTIONS = {
    "market-data-yahoo": "Yahoo Finance historical OHLCV retrieval and data-quality checks; research only.",
}

STOOQ_SKILL_DESCRIPTIONS = {
    "market-data-stooq": "Stooq daily OHLCV retrieval and historical data-quality checks; research only.",
}

SOCIAL_RESEARCH_SKILL_DESCRIPTIONS = {
    "social-research": "Source-linked public social/community research via approved RSS feeds; coverage-limited and non-predictive.",
}

QUANT_RESEARCH_SKILL_DESCRIPTIONS = {
    "quant-research-evaluation": "Chronological evaluation, leakage checks, reproducibility and evidence-first research QA; informed by Qlib concepts.",
}

QLIB_SKILL_DESCRIPTIONS = {
    "qlib-research": "Qlib-inspired experiment design, chronological evaluation, and reproducible quantitative research; no copied Qlib implementation code.",
}

N8N_SKILL_DESCRIPTIONS = {
    "n8n-workflow-check": "Create, inspect and structurally validate n8n workflow exports; runtime execution requires a separate disposable n8n instance.",
}

UI_SKILL_DESCRIPTIONS = {
    "stageshow": "Create polished React product UI mockups, dashboard stills, and cursor/motion demos; use only for frontend/design tasks.",
}

# AutoHedge-derived playbooks. Research-only; no signing, credentials or order routing.
AUTOHEDGE_SKILL_DESCRIPTIONS = {
    "autohedge-agent-analysis": "AutoHedge multi-agent research reasoning (thesis, quant, sentiment, risk) adapted to paper research only.",
    "autohedge-market-making-research": "Historical replay of AutoHedge's experimental market-making strategy against imported trade logs; simulation only.",
    "autohedge-execution-architecture-review": "Read-only architecture review of AutoHedge signing/order flow; reference for security review, never an execution capability.",
}

FREQTRADE_SKILL_DESCRIPTIONS = {
    "freqtrade-backtest-research": "Freqtrade-derived rigorous backtesting methodology: lookahead/recursive checks, fees, walk-forward tuning and reproducibility; paper research only.",
}

TREDYE_SKILL_DESCRIPTIONS = {
    "tredye-market-structure-research": "Tredye-inspired multi-venue crypto, gold and NSE market-structure research; provenance-first and no broker execution.",
}


def list_skills():
    """Return only allowlisted research playbooks present in the repository."""
    trading = [
        {
            "id": slug,
            "description": description,
            "path": f".agents/skills/day-trader-skill/{slug}/SKILL.md",
            "available": (SKILL_ROOT / slug / "SKILL.md").is_file(),
            "mode": "research_and_paper_only",
            "requires_external_tools": False,
        }
        for slug, description in SKILL_DESCRIPTIONS.items()
    ]
    engineering = [
        {
            "id": slug,
            "description": description,
            "path": f".agents/skills/rea/{slug}/SKILL.md",
            "available": (REA_SKILL_ROOT / slug / "SKILL.md").is_file(),
            "mode": "engineering_research",
            "requires_external_tools": True,
        }
        for slug, description in REA_SKILL_DESCRIPTIONS.items()
    ]
    ui_design = [
        {
            "id": slug,
            "description": description,
            "path": ".agents/skills/stageshow/SKILL.md",
            "available": (STAGESHOW_SKILL_ROOT / "SKILL.md").is_file(),
            "mode": "ui_design_only",
            "requires_external_tools": True,
        }
        for slug, description in UI_SKILL_DESCRIPTIONS.items()
    ]
    market_data = [
        {
            "id": slug,
            "description": description,
            "path": ".agents/skills/market-data-yahoo/SKILL.md",
            "available": (MARKET_DATA_SKILL_ROOT / "SKILL.md").is_file(),
            "mode": "market_data_research_only",
            "requires_external_tools": True,
        }
        for slug, description in MARKET_DATA_SKILL_DESCRIPTIONS.items()
    ]
    stooq_data = [
        {
            "id": slug,
            "description": description,
            "path": ".agents/skills/market-data-stooq/SKILL.md",
            "available": (STOOQ_SKILL_ROOT / "SKILL.md").is_file(),
            "mode": "market_data_research_only",
            "requires_external_tools": True,
        }
        for slug, description in STOOQ_SKILL_DESCRIPTIONS.items()
    ]
    quant_research = [
        {
            "id": slug,
            "description": description,
            "path": ".agents/skills/quant-research-evaluation/SKILL.md",
            "available": (QUANT_RESEARCH_SKILL_ROOT / "SKILL.md").is_file(),
            "mode": "research_evaluation_only",
            "requires_external_tools": False,
        }
        for slug, description in QUANT_RESEARCH_SKILL_DESCRIPTIONS.items()
    ]
    qlib_research = [
        {
            "id": slug,
            "description": description,
            "path": ".agents/skills/qlib-research/SKILL.md",
            "available": (QLIB_SKILL_ROOT / "SKILL.md").is_file(),
            "mode": "research_evaluation_only",
            "requires_external_tools": False,
            "upstream": "https://github.com/microsoft/qlib",
            "license_review_required_before_code_import": True,
        }
        for slug, description in QLIB_SKILL_DESCRIPTIONS.items()
    ]
    n8n_automation = [
        {
            "id": slug,
            "description": description,
            "path": ".agents/skills/n8n-workflow-check/SKILL.md",
            "available": (N8N_SKILL_ROOT / "SKILL.md").is_file(),
            "mode": "workflow_review_only",
            "requires_external_tools": True,
            "workflow_activation": False,
        }
        for slug, description in N8N_SKILL_DESCRIPTIONS.items()
    ]
    social_research = [
        {
            "id": slug,
            "description": description,
            "path": ".agents/skills/social-research/SKILL.md",
            "available": (SOCIAL_RESEARCH_SKILL_ROOT / "SKILL.md").is_file(),
            "mode": "social_research_only",
            "requires_external_tools": True,
        }
        for slug, description in SOCIAL_RESEARCH_SKILL_DESCRIPTIONS.items()
    ]
    autohedge = [
        {
            "id": slug,
            "description": description,
            "path": f".agents/skills/{slug}/SKILL.md",
            "available": (AUTOHEDGE_SKILL_ROOT / slug / "SKILL.md").is_file(),
            "mode": "research_and_paper_only",
            "requires_external_tools": False,
            "broker_execution": False,
        }
        for slug, description in AUTOHEDGE_SKILL_DESCRIPTIONS.items()
    ]
    freqtrade = [
        {
            "id": slug,
            "description": description,
            "path": f".agents/skills/{slug}/SKILL.md",
            "available": (FREQTRADE_SKILL_ROOT / slug / "SKILL.md").is_file(),
            "mode": "research_and_paper_only",
            "requires_external_tools": False,
            "broker_execution": False,
        }
        for slug, description in FREQTRADE_SKILL_DESCRIPTIONS.items()
    ]
    tredye = [{
        "id": slug,
        "description": description,
        "path": ".agents/skills/tredye-market-structure-research/SKILL.md",
        "available": (TREDYE_SKILL_ROOT / "SKILL.md").is_file(),
        "mode": "market_structure_research_only",
        "requires_external_tools": True,
        "broker_execution": False,
    } for slug, description in TREDYE_SKILL_DESCRIPTIONS.items()]
    return trading + engineering + ui_design + market_data + stooq_data + quant_research + qlib_research + social_research + n8n_automation + autohedge + freqtrade + tredye + list_pack_skills()


def load_skill(slug: str):
    """Load one allowlisted playbook; never resolve caller-supplied filesystem paths."""
    if slug.startswith("mm-skill-"):
        return load_pack_skill(slug)
    if slug in SKILL_DESCRIPTIONS:
        root = SKILL_ROOT
        description = SKILL_DESCRIPTIONS[slug]
        mode = "research_and_paper_only"
        requires_external_tools = False
    elif slug in REA_SKILL_DESCRIPTIONS:
        root = REA_SKILL_ROOT
        description = REA_SKILL_DESCRIPTIONS[slug]
        mode = "engineering_research"
        requires_external_tools = True
    elif slug in N8N_SKILL_DESCRIPTIONS:
        root = N8N_SKILL_ROOT
        description = N8N_SKILL_DESCRIPTIONS[slug]
        mode = "workflow_review_only"
        requires_external_tools = True
    elif slug in UI_SKILL_DESCRIPTIONS:
        root = STAGESHOW_SKILL_ROOT
        description = UI_SKILL_DESCRIPTIONS[slug]
        mode = "ui_design_only"
        requires_external_tools = True
    elif slug in MARKET_DATA_SKILL_DESCRIPTIONS:
        root = MARKET_DATA_SKILL_ROOT
        description = MARKET_DATA_SKILL_DESCRIPTIONS[slug]
        mode = "market_data_research_only"
        requires_external_tools = True
    elif slug in STOOQ_SKILL_DESCRIPTIONS:
        root = STOOQ_SKILL_ROOT
        description = STOOQ_SKILL_DESCRIPTIONS[slug]
        mode = "market_data_research_only"
        requires_external_tools = True
    elif slug in SOCIAL_RESEARCH_SKILL_DESCRIPTIONS:
        root = SOCIAL_RESEARCH_SKILL_ROOT
        description = SOCIAL_RESEARCH_SKILL_DESCRIPTIONS[slug]
        mode = "social_research_only"
        requires_external_tools = True
    elif slug in QUANT_RESEARCH_SKILL_DESCRIPTIONS:
        root = QUANT_RESEARCH_SKILL_ROOT
        description = QUANT_RESEARCH_SKILL_DESCRIPTIONS[slug]
        mode = "research_evaluation_only"
        requires_external_tools = False
    elif slug in QLIB_SKILL_DESCRIPTIONS:
        root = QLIB_SKILL_ROOT
        description = QLIB_SKILL_DESCRIPTIONS[slug]
        mode = "research_evaluation_only"
        requires_external_tools = False
    elif slug in AUTOHEDGE_SKILL_DESCRIPTIONS:
        root = AUTOHEDGE_SKILL_ROOT
        description = AUTOHEDGE_SKILL_DESCRIPTIONS[slug]
        mode = "research_and_paper_only"
        requires_external_tools = False
    elif slug in FREQTRADE_SKILL_DESCRIPTIONS:
        root = FREQTRADE_SKILL_ROOT
        description = FREQTRADE_SKILL_DESCRIPTIONS[slug]
        mode = "research_and_paper_only"
        requires_external_tools = False
    elif slug in TREDYE_SKILL_DESCRIPTIONS:
        root = TREDYE_SKILL_ROOT
        description = TREDYE_SKILL_DESCRIPTIONS[slug]
        mode = "market_structure_research_only"
        requires_external_tools = True
    else:
        raise KeyError(slug)

    path = root / "SKILL.md" if slug in N8N_SKILL_DESCRIPTIONS or slug in UI_SKILL_DESCRIPTIONS or slug in MARKET_DATA_SKILL_DESCRIPTIONS or slug in STOOQ_SKILL_DESCRIPTIONS or slug in QUANT_RESEARCH_SKILL_DESCRIPTIONS or slug in SOCIAL_RESEARCH_SKILL_DESCRIPTIONS or slug in QLIB_SKILL_DESCRIPTIONS or slug in TREDYE_SKILL_DESCRIPTIONS else root / slug / "SKILL.md"
    if not path.is_file():
        raise FileNotFoundError(slug)
    return {
        "id": slug,
        "description": description,
        "content": path.read_text(encoding="utf-8"),
        "mode": mode,
        "requires_external_tools": requires_external_tools,
        "broker_execution": False,
    }


QLIB_RESEARCH_PROTOCOL = {
    "protocol_id": "qlib-historical-evaluation-v1",
    "skill_id": "qlib-research",
    "mode": "advisory_checklist",
    "steps": [
        "Define research question, target, horizon, dataset, and experiment version.",
        "Check data provenance, timestamps, missing values, duplicates, universe assumptions, and corporate actions.",
        "Use chronological train/validation/test splits; fit preprocessing on training data only.",
        "Check look-ahead leakage, publication delays, rolling-window overlap, and survivorship bias.",
        "Compare a simple baseline with the candidate; report sample counts, coverage, uncertainty, and time-window stability.",
        "Document retrospective transaction-cost and slippage assumptions; do not present simulation as live performance.",
        "Record inputs, configuration, dataset identifiers, code revision, metrics, warnings, and random seeds.",
        "Require tests, independent review, and rollback planning before adopting changes.",
    ],
    "required_outputs": [
        "Experiment ID and version",
        "Dataset source, retrieval time, status, and date range",
        "Split boundaries and leakage checks",
        "Baseline and candidate metrics with sample counts",
        "Robustness checks and uncertainty",
        "Limitations and reviewer decision",
        "Reproduction command or procedure",
    ],
    "research_only": True,
    "broker_execution": False,
    "autonomous_model_update": False,
    "enforcement": "advisory_only_not_automatically_applied_to_node_execution",
}


def build_skill_protocol(slug: str) -> dict | None:
    """Return a fixed, allowlisted advisory protocol for supported research skills."""
    if slug == "qlib-research":
        # Return a fresh object so callers cannot mutate the module-level template.
        return {
            **QLIB_RESEARCH_PROTOCOL,
            "steps": list(QLIB_RESEARCH_PROTOCOL["steps"]),
            "required_outputs": list(QLIB_RESEARCH_PROTOCOL["required_outputs"]),
        }
    return None
