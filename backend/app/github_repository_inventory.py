"""Bounded, commit-pinned GitHub tree inventory and dependency manifest mapping.

This module reads Git tree metadata only. It does not download or execute source
code, resolve/install dependencies, or approve reuse.
"""
from __future__ import annotations

import re
from urllib.parse import quote

from .github_pinned_extraction import _get_json, _REPO, _SHA, _API

_MAX_ENTRIES = 5000
_MAX_MANIFESTS = 80
_MANIFESTS = {
    "pyproject.toml": "python_project",
    "requirements.txt": "python_requirements",
    "requirements-dev.txt": "python_requirements",
    "poetry.lock": "python_lock",
    "pipfile": "python_pipenv",
    "pipfile.lock": "python_pipenv_lock",
    "setup.py": "python_setup",
    "setup.cfg": "python_setup_config",
    "package.json": "node_project",
    "package-lock.json": "node_lock",
    "pnpm-lock.yaml": "node_lock",
    "yarn.lock": "node_lock",
    "bun.lock": "node_lock",
    "bun.lockb": "node_lock_binary",
    "cargo.toml": "rust_project",
    "cargo.lock": "rust_lock",
    "go.mod": "go_module",
    "go.sum": "go_checksum",
    "gemfile": "ruby_project",
    "gemfile.lock": "ruby_lock",
    "composer.json": "php_project",
    "composer.lock": "php_lock",
    "pom.xml": "java_maven",
    "build.gradle": "java_gradle",
    "build.gradle.kts": "java_gradle_kotlin",
    "gradle.lockfile": "java_gradle_lock",
    "mix.exs": "elixir_project",
    "mix.lock": "elixir_lock",
    "pubspec.yaml": "dart_flutter_project",
    "pubspec.lock": "dart_flutter_lock",
    "deno.json": "deno_project",
    "deno.jsonc": "deno_project",
    "requirements": "python_requirements",
}
_SKIP_PARTS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "vendor"}


def inventory_pinned_repository(*, repository_url: str, commit_sha: str,
                                max_entries: int = 2000) -> dict:
    """Inventory a repository tree at an immutable commit; metadata only."""
    if not isinstance(repository_url, str) or len(repository_url) > 300:
        raise ValueError("repository_url must be a valid public GitHub repository URL")
    match = _REPO.fullmatch(repository_url.strip())
    if not match:
        raise ValueError("repository_url must be a public GitHub repository URL")
    owner, repo = match.groups()
    if owner in {".", ".."} or repo in {".", ".."}:
        raise ValueError("invalid repository owner or name")
    if not isinstance(commit_sha, str) or not _SHA.fullmatch(commit_sha):
        raise ValueError("commit_sha must be a full 40-character Git commit SHA")
    if isinstance(max_entries, bool) or not isinstance(max_entries, int) or not 1 <= max_entries <= _MAX_ENTRIES:
        raise ValueError("max_entries must be between 1 and 5000")

    sha = commit_sha.lower()
    commit = _get_json(f"{_API}/repos/{owner}/{repo}/commits/{sha}")
    if not isinstance(commit, dict) or str(commit.get("sha", "")).lower() != sha:
        raise ValueError("GitHub commit response did not match the requested pinned SHA")
    tree_sha = commit.get("commit", {}).get("tree", {}).get("sha") if isinstance(commit.get("commit"), dict) else None
    if not isinstance(tree_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", tree_sha):
        raise ValueError("pinned commit did not contain a valid tree SHA")

    tree = _get_json(f"{_API}/repos/{owner}/{repo}/git/trees/{tree_sha}?recursive=1")
    if not isinstance(tree, dict) or not isinstance(tree.get("tree"), list):
        raise ValueError("GitHub returned an unsupported Git tree response")
    if tree.get("truncated") is True:
        return {
            "repository_url": f"https://github.com/{owner}/{repo}",
            "commit_sha": sha, "tree_sha": tree_sha,
            "inventory_status": "incomplete_tree_truncated",
            "entry_count_returned": len(tree["tree"]),
            "tree_truncated": True, "entries": [], "dependency_manifests": [],
            "dependency_mapping_complete": False, "code_executed": False,
            "execution_allowed": False,
            "note": "GitHub truncated the recursive tree; no complete inventory or dependency map is claimed.",
        }

    entries = []
    manifests = []
    for item in tree["tree"]:
        if not isinstance(item, dict):
            continue
        path = item.get("path")
        kind = item.get("type")
        if not isinstance(path, str) or len(path) > 1000 or path.startswith("/") or "\\" in path:
            continue
        parts = path.split("/")
        if any(part in {"", ".", ".."} for part in parts) or any(part.lower() in _SKIP_PARTS for part in parts):
            continue
        if kind not in {"blob", "tree", "commit"}:
            continue
        if len(entries) >= max_entries:
            break
        entry = {
            "path": path, "type": kind,
            "mode": item.get("mode") if isinstance(item.get("mode"), str) else None,
            "sha": item.get("sha") if isinstance(item.get("sha"), str) else None,
            "size_bytes": item.get("size") if isinstance(item.get("size"), int) else None,
        }
        entries.append(entry)
        if kind == "blob" and path.split("/")[-1].lower() in _MANIFESTS and len(manifests) < _MAX_MANIFESTS:
            manifests.append({
                "path": path,
                "manifest_type": _MANIFESTS[path.split("/")[-1].lower()],
                "blob_sha": entry["sha"],
                "size_bytes": entry["size_bytes"],
                "content_fetched": False,
                "dependencies_resolved": False,
            })

    file_count = sum(item["type"] == "blob" for item in entries)
    dir_count = sum(item["type"] == "tree" for item in entries)
    return {
        "repository_url": f"https://github.com/{owner}/{repo}",
        "commit_sha": sha, "tree_sha": tree_sha,
        "inventory_status": "complete" if len(tree["tree"]) <= max_entries else "entry_limit_reached",
        "entry_count_returned": len(tree["tree"]),
        "entry_count_included": len(entries),
        "file_count_included": file_count, "directory_count_included": dir_count,
        "tree_truncated": False, "entries": entries,
        "dependency_manifests": manifests,
        "dependency_manifest_count": len(manifests),
        "dependency_mapping": "manifest_presence_only",
        "dependency_mapping_complete": False,
        "manifest_contents_fetched": False,
        "dependency_resolution_or_installation": False,
        "code_executed": False, "execution_allowed": False,
        "automatic_copy_allowed": False, "automatic_promotion_allowed": False,
        "note": "Manifest presence is a discovery hint only. Exact dependency versions and transitive dependencies are not resolved until a separately approved, bounded review step.",
    }
