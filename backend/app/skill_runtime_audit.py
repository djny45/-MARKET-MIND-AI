"""Read-only audit of skill assignment, catalog availability and execution evidence.

A worker skill reference is not proof that a model used the playbook. This
module deliberately reports assignment/loadability separately from execution.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from .skill_catalog import list_skills, load_skill
from .workers import list_workers


def skill_runtime_audit() -> dict[str, Any]:
    """Return per-skill assignment and loadability; never claim execution."""
    catalog = {item["id"]: item for item in list_skills()}
    workers = list_workers()
    assigned: dict[str, list[str]] = defaultdict(list)
    unresolved_refs: list[dict[str, str]] = []

    for worker in workers:
        refs = worker.get("skill_refs", [])
        if not isinstance(refs, list):
            unresolved_refs.append({
                "worker_id": worker.get("id", "unknown"),
                "skill_id": "",
                "reason": "invalid_skill_refs",
            })
            continue
        for skill_id in refs:
            if not isinstance(skill_id, str) or skill_id not in catalog:
                unresolved_refs.append({
                    "worker_id": worker.get("id", "unknown"),
                    "skill_id": str(skill_id),
                    "reason": "not_in_allowlisted_catalog",
                })
                continue
            assigned[skill_id].append(worker["id"])

    rows = []
    status_counts: Counter[str] = Counter()
    for skill_id, skill in sorted(catalog.items()):
        try:
            loaded = load_skill(skill_id)
            loadable = bool(str(loaded.get("content", "")).strip())
            load_error = None
        except (KeyError, FileNotFoundError, OSError, ValueError) as exc:
            loadable = False
            load_error = type(exc).__name__

        if not skill.get("available"):
            status = "unavailable"
        elif not loadable:
            status = "registered_not_loadable"
        elif assigned.get(skill_id):
            status = "assigned_and_loadable"
        else:
            status = "loadable_unassigned"

        status_counts[status] += 1
        rows.append({
            "skill_id": skill_id,
            "description": skill.get("description", ""),
            "assigned_worker_count": len(assigned.get(skill_id, [])),
            "assigned_worker_ids": assigned.get(skill_id, []),
            "catalog_available": bool(skill.get("available")),
            "loadable": loadable,
            "status": status,
            "load_error_type": load_error,
            "execution_proven": False,
            "execution_status": "not_instrumented",
        })

    return {
        "workers_total": len(workers),
        "catalog_skills_total": len(catalog),
        "assigned_skill_count": sum(bool(ids) for ids in assigned.values()),
        "unresolved_worker_skill_reference_count": len(unresolved_refs),
        "status_counts": dict(sorted(status_counts.items())),
        "skills": rows,
        "unresolved_references": unresolved_refs,
        "execution_evidence": {
            "proven": False,
            "status": "not_instrumented",
            "reason": (
                "The current task executor does not load selected skill playbook "
                "content into the model invocation or emit per-skill execution events."
            ),
        },
        "safety": {
            "read_only_audit": True,
            "paper_trading": False,
            "broker_execution": False,
        },
    }
