"""Deterministic, fixture-only GitHub adaptation proof harness.

This v1 proves the control flow and evidence contract. It does NOT clone a
repository, execute third-party code, install dependencies, or create a real OS
sandbox. The "sandbox check" is a deterministic policy/fixture validation.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .github_repository_inventory import inventory_pinned_repository


HARNESS_VERSION = "github-adaptation-harness-v1"
_ALLOWED_INVENTORY = {"complete", "entry_limit_reached"}


def _canonical_digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def summarize_inventory(inventory: dict) -> dict:
    """Produce a stable, bounded summary from an inventory result."""
    if not isinstance(inventory, dict):
        raise ValueError("inventory must be an object")
    status = inventory.get("inventory_status")
    if status not in _ALLOWED_INVENTORY:
        raise ValueError("inventory is incomplete or unsupported; adaptation proof blocked")
    commit_sha = inventory.get("commit_sha")
    tree_sha = inventory.get("tree_sha")
    if not isinstance(commit_sha, str) or len(commit_sha) != 40:
        raise ValueError("inventory is missing a full pinned commit SHA")
    if not isinstance(tree_sha, str) or len(tree_sha) != 40:
        raise ValueError("inventory is missing a verified tree SHA")
    entries = inventory.get("entries")
    manifests = inventory.get("dependency_manifests")
    if not isinstance(entries, list) or not isinstance(manifests, list):
        raise ValueError("inventory entries and dependency manifests must be lists")

    extensions: dict[str, int] = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            continue
        leaf = entry["path"].rsplit("/", 1)[-1]
        suffix = leaf.rsplit(".", 1)[-1].lower() if "." in leaf else "[no-extension]"
        extensions[suffix] = extensions.get(suffix, 0) + 1
    summary = {
        "repository_url": inventory.get("repository_url"),
        "commit_sha": commit_sha,
        "tree_sha": tree_sha,
        "inventory_status": status,
        "entry_count": len(entries),
        "file_count": inventory.get("file_count_included", 0),
        "directory_count": inventory.get("directory_count_included", 0),
        "dependency_manifest_count": len(manifests),
        "dependency_manifest_types": sorted({m.get("manifest_type", "unknown") for m in manifests if isinstance(m, dict)}),
        "extension_counts": dict(sorted(extensions.items())),
        "dependency_mapping_complete": False,
        "summary_sha256": None,
    }
    summary["summary_sha256"] = _canonical_digest({k: v for k, v in summary.items() if k != "summary_sha256"})
    return summary


def run_fixture_sandbox_check(summary: dict, fixture: dict) -> dict:
    """Validate an inert fixture contract; never executes repository code."""
    if not isinstance(summary, dict) or not isinstance(fixture, dict):
        raise ValueError("summary and fixture must be objects")
    required = {"expected_commit_sha", "expected_summary_sha256", "max_manifest_count"}
    if not required.issubset(fixture):
        raise ValueError("fixture is missing required deterministic expectations")
    checks = {
        "pinned_commit_matches": fixture["expected_commit_sha"] == summary.get("commit_sha"),
        "summary_digest_matches": fixture["expected_summary_sha256"] == summary.get("summary_sha256"),
        "manifest_limit_respected": (
            isinstance(fixture["max_manifest_count"], int)
            and not isinstance(fixture["max_manifest_count"], bool)
            and fixture["max_manifest_count"] >= 0
            and summary.get("dependency_manifest_count", 0) <= fixture["max_manifest_count"]
        ),
        "inventory_is_complete": summary.get("inventory_status") == "complete",
    }
    passed = all(checks.values())
    return {
        "harness_version": HARNESS_VERSION,
        "check_type": "inert_fixture_policy_validation",
        "status": "passed" if passed else "failed",
        "checks": checks,
        "repository_code_executed": False,
        "dependencies_installed": False,
        "network_access_for_candidate_code": False,
        "production_workspace_touched": False,
        "promotion_allowed": False,
        "result_sha256": _canonical_digest(checks),
    }


def build_reproducible_evidence(inventory: dict, summary: dict, sandbox_result: dict) -> dict:
    """Create a stable evidence envelope; timestamps are supplied by the caller."""
    if not isinstance(sandbox_result, dict) or sandbox_result.get("harness_version") != HARNESS_VERSION:
        raise ValueError("unsupported sandbox result")
    evidence = {
        "record_type": "github_adaptation_harness_evidence",
        "harness_version": HARNESS_VERSION,
        "repository_url": inventory.get("repository_url"),
        "commit_sha": inventory.get("commit_sha"),
        "tree_sha": inventory.get("tree_sha"),
        "inventory_status": inventory.get("inventory_status"),
        "summary_sha256": summary.get("summary_sha256"),
        "sandbox_result_sha256": sandbox_result.get("result_sha256"),
        "sandbox_status": sandbox_result.get("status"),
        "code_executed": False,
        "dependencies_installed": False,
        "automatic_copy_allowed": False,
        "automatic_promotion_allowed": False,
    }
    evidence["evidence_sha256"] = _canonical_digest(evidence)
    return evidence


def run_repository_adaptation_proof(*, repository_url: str, commit_sha: str,
                                    fixture: dict, max_entries: int = 2000) -> dict:
    """Run pinned inventory -> summary -> inert fixture check -> evidence."""
    inventory = inventory_pinned_repository(
        repository_url=repository_url, commit_sha=commit_sha, max_entries=max_entries,
    )
    summary = summarize_inventory(inventory)
    sandbox = run_fixture_sandbox_check(summary, fixture)
    evidence = build_reproducible_evidence(inventory, summary, sandbox)
    return {
        "inventory": inventory,
        "summary": summary,
        "sandbox_check": sandbox,
        "evidence": evidence,
        "proof_status": "passed" if sandbox["status"] == "passed" else "failed",
        "real_sandbox_execution": False,
        "third_party_code_execution": False,
    }
