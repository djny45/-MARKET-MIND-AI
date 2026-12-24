import unittest
from unittest.mock import patch

from app.github_adaptation_harness import (
    build_reproducible_evidence,
    run_fixture_sandbox_check,
    run_repository_adaptation_proof,
    summarize_inventory,
)

SHA = "a" * 40
TREE = "b" * 40


def inventory(status="complete"):
    return {
        "repository_url": "https://github.com/example/demo",
        "commit_sha": SHA,
        "tree_sha": TREE,
        "inventory_status": status,
        "entry_count_returned": 3,
        "entry_count_included": 3,
        "file_count_included": 2,
        "directory_count_included": 1,
        "tree_truncated": False,
        "entries": [
            {"path": "README.md", "type": "blob"},
            {"path": "src/main.py", "type": "blob"},
            {"path": "src", "type": "tree"},
        ],
        "dependency_manifests": [
            {"path": "pyproject.toml", "manifest_type": "python_project"},
        ],
        "dependency_mapping_complete": False,
        "code_executed": False,
        "execution_allowed": False,
    }


class GitHubAdaptationHarnessTests(unittest.TestCase):
    def test_summary_is_deterministic_and_bounded(self):
        first = summarize_inventory(inventory())
        second = summarize_inventory(inventory())
        self.assertEqual(first, second)
        self.assertEqual(first["summary_sha256"], second["summary_sha256"])
        self.assertEqual(first["dependency_manifest_count"], 1)
        self.assertFalse(first["dependency_mapping_complete"])

    def test_incomplete_inventory_blocks_summary(self):
        with self.assertRaises(ValueError):
            summarize_inventory(inventory("incomplete_tree_truncated"))

    def test_fixture_check_is_inert_and_passes_expected_contract(self):
        summary = summarize_inventory(inventory())
        fixture = {
            "expected_commit_sha": SHA,
            "expected_summary_sha256": summary["summary_sha256"],
            "max_manifest_count": 1,
        }
        result = run_fixture_sandbox_check(summary, fixture)
        self.assertEqual(result["status"], "passed")
        self.assertFalse(result["repository_code_executed"])
        self.assertFalse(result["dependencies_installed"])
        self.assertFalse(result["promotion_allowed"])

    def test_fixture_mismatch_fails_closed(self):
        summary = summarize_inventory(inventory())
        result = run_fixture_sandbox_check(summary, {
            "expected_commit_sha": "c" * 40,
            "expected_summary_sha256": "0" * 64,
            "max_manifest_count": 0,
        })
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["promotion_allowed"])

    def test_evidence_digest_is_reproducible(self):
        inv = inventory()
        summary = summarize_inventory(inv)
        sandbox = run_fixture_sandbox_check(summary, {
            "expected_commit_sha": SHA,
            "expected_summary_sha256": summary["summary_sha256"],
            "max_manifest_count": 1,
        })
        one = build_reproducible_evidence(inv, summary, sandbox)
        two = build_reproducible_evidence(inv, summary, sandbox)
        self.assertEqual(one, two)
        self.assertEqual(len(one["evidence_sha256"]), 64)
        self.assertFalse(one["automatic_promotion_allowed"])

    @patch("app.github_adaptation_harness.inventory_pinned_repository")
    def test_end_to_end_proof_calls_inventory_and_returns_evidence(self, get_inventory):
        get_inventory.return_value = inventory()
        expected = summarize_inventory(inventory())
        result = run_repository_adaptation_proof(
            repository_url="https://github.com/example/demo",
            commit_sha=SHA,
            fixture={
                "expected_commit_sha": SHA,
                "expected_summary_sha256": expected["summary_sha256"],
                "max_manifest_count": 1,
            },
        )
        self.assertEqual(result["proof_status"], "passed")
        self.assertEqual(result["evidence"]["commit_sha"], SHA)
        self.assertFalse(result["third_party_code_execution"])
        get_inventory.assert_called_once()


if __name__ == "__main__":
    unittest.main()
