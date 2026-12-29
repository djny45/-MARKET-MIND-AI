"""Bounded operational health check for the dedicated agent-supervisor service.

Reads the persisted supervisor heartbeat and verifies the recorded process and
SQLite integrity. Never prints environment values, credentials, task payloads
or container logs. Used by Docker Compose healthcheck and deploy_check.sh.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from .analytical_agent_tasks import agent_supervisor_status


def supervisor_health_check() -> dict:
    status = agent_supervisor_status()
    health = status.get("supervisor_health")
    heartbeat = status.get("supervisor_heartbeat") or {}
    db_path = Path(os.getenv("MARKET_MIND_DB", "./data/market_mind.db"))
    integrity = "unavailable"
    try:
        if db_path.is_file():
            from . import sqlite_tuning

            conn = sqlite_tuning.connect(db_path, timeout=3)
            try:
                conn.execute("PRAGMA query_only=ON")
                integrity = conn.execute("PRAGMA quick_check").fetchone()[0]
            finally:
                conn.close()
    except (sqlite3.Error, OSError):
        integrity = "error"
    ok = health in {"healthy", "starting"} and integrity == "ok"
    return {
        "status": "healthy" if ok else "unhealthy",
        "supervisor_health": health,
        "heartbeat_age_seconds": heartbeat.get("heartbeat_age_seconds"),
        "process_alive": heartbeat.get("process_alive"),
        "poll_interval_seconds": heartbeat.get("poll_interval_seconds"),
        "max_concurrency": heartbeat.get("max_concurrency"),
        "sqlite_quick_check": integrity,
        "status_counts": status.get("status_counts"),
        "queue_storage": "shared_sqlite_database",
        "boundary": "research_only_no_broker_no_order_execution",
    }


def main() -> int:
    result = supervisor_health_check()
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 0 if result["status"] == "healthy" else 1


if __name__ == "__main__":
    raise SystemExit(main())
