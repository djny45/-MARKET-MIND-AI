import unittest
from unittest.mock import patch

from app.github_repository_inventory import inventory_pinned_repository

SHA = "a" * 40
TREE = "b" * 40


class GitHubRepositoryInventoryTests(unittest.TestCase):
    def commit(self):
        return {"sha": SHA, "commit": {"tree": {"sha": TREE}}}

    @patch("app.github_repository_inventory._get_json")
    def test_returns_pinned_tree_and_dependency_manifest_hints(self, get):
        get.side_effect = [
            self.commit(),
            {"truncated": False, "tree": [
                {"path": "README.md", "type": "blob", "sha": "1" * 40, "size": 20},
                {"path": "backend/pyproject.toml", "type": "blob", "sha": "2" * 40, "size": 100},
                {"path": "frontend/package.json", "type": "blob", "sha": "3" * 40, "size": 80},
                {"path": "node_modules/pkg/package.json", "type": "blob", "sha": "4" * 40, "size": 5},
                {"path": "backend", "type": "tree", "sha": "5" * 40},
            ]},
        ]
        result = inventory_pinned_repository(repository_url="https://github.com/org/repo", commit_sha=SHA)
        self.assertEqual(result["commit_sha"], SHA)
        self.assertEqual(result["inventory_status"], "complete")
        self.assertEqual(result["file_count_included"], 3)
        self.assertEqual([x["manifest_type"] for x in result["dependency_manifests"]],
                         ["python_project", "node_project"])
        self.assertFalse(result["dependency_mapping_complete"])
        self.assertFalse(result["code_executed"])
        self.assertEqual(get.call_count, 2)

    @patch("app.github_repository_inventory._get_json")
    def test_fails_closed_on_truncated_github_tree(self, get):
        get.side_effect = [self.commit(), {"truncated": True, "tree": [{"path": "x", "type": "blob"}]}]
        result = inventory_pinned_repository(repository_url="https://github.com/org/repo", commit_sha=SHA)
        self.assertEqual(result["inventory_status"], "incomplete_tree_truncated")
        self.assertEqual(result["entries"], [])
        self.assertFalse(result["dependency_mapping_complete"])
        self.assertFalse(result["execution_allowed"])

    @patch("app.github_repository_inventory._get_json")
    def test_enforces_entry_limit(self, get):
        get.side_effect = [self.commit(), {"truncated": False, "tree": [
            {"path": f"file-{i}.txt", "type": "blob", "sha": "c" * 40, "size": 1}
            for i in range(4)
        ]}]
        result = inventory_pinned_repository(
            repository_url="https://github.com/org/repo", commit_sha=SHA, max_entries=2
        )
        self.assertEqual(result["entry_count_included"], 2)
        self.assertEqual(result["inventory_status"], "entry_limit_reached")

    def test_rejects_unpinned_or_unsafe_inputs(self):
        with self.assertRaises(ValueError):
            inventory_pinned_repository(repository_url="https://evil.example/org/repo", commit_sha=SHA)
        with self.assertRaises(ValueError):
            inventory_pinned_repository(repository_url="https://github.com/org/repo", commit_sha="main")
        with self.assertRaises(ValueError):
            inventory_pinned_repository(repository_url="https://github.com/org/repo", commit_sha=SHA, max_entries=0)


if __name__ == "__main__":
    unittest.main()
