import json

import pytest

from app.quant_research_sources import (
    ResearchSourceError,
    build_quant_research_plan,
    list_research_sources,
    resolve_research_sources,
    validate_research_artifact,
)


def test_registry_exposes_exact_three_sources():
    sources = list_research_sources()
    assert {source["id"] for source in sources} == {
        "quantfinance_training", "orderbook_reference", "quant_developer_resources"
    }
    assert all(source["license_review_status"] == "unverified" for source in sources)


def test_resolve_sources_is_reference_only():
    result = resolve_research_sources(["orderbook_reference"])
    assert result[0]["adapter_status"] == "resolved_reference_only"
    assert result[0]["content_digest"] is None
    assert "No upstream code" in result[0]["limitations"][2]


def test_unknown_or_duplicate_source_rejected():
    with pytest.raises(ResearchSourceError):
        resolve_research_sources(["some_random_repo"])
    with pytest.raises(ResearchSourceError):
        resolve_research_sources(["orderbook_reference", "orderbook_reference"])


def test_disabled_source_fails_closed(tmp_path):
    registry = {
        "schema_version": 1,
        "sources": [
            {"id": "quantfinance_training", "enabled": False},
            {"id": "orderbook_reference", "enabled": True},
            {"id": "quant_developer_resources", "enabled": True}
        ]
    }
    path = tmp_path / "registry.json"
    path.write_text(json.dumps(registry), encoding="utf-8")
    with pytest.raises(ResearchSourceError, match="disabled"):
        resolve_research_sources(["quantfinance_training"], path)


def test_plan_contains_governance_and_three_specialist_stages():
    plan = build_quant_research_plan("Review quantitative research foundations.")
    assert plan["research_only"] is True
    assert plan["broker_execution"] is False
    assert plan["external_code_execution"] is False
    assert plan["require_human_review"] is True
    assert len([stage for stage in plan["stages"] if stage["kind"] == "specialist_research"]) == 3
    assert plan["stages"][-1]["status"] == "blocked_until_human_approval"


def test_plan_rejects_invalid_brief_and_worker_count():
    with pytest.raises(ResearchSourceError):
        build_quant_research_plan(" ")
    with pytest.raises(ResearchSourceError):
        build_quant_research_plan("valid brief", max_specialists=4)


def test_artifact_citations_must_be_registered():
    valid = validate_research_artifact(
        {"citations": [{"source_id": "orderbook_reference", "url": "https://github.com/Tzadiko/Orderbook"}]},
        ["orderbook_reference"],
    )
    assert valid["valid"] is True
    assert valid["verified_truth"] is False
    with pytest.raises(ResearchSourceError):
        validate_research_artifact({"citations": [{"source_id": "unknown"}]}, ["orderbook_reference"])
