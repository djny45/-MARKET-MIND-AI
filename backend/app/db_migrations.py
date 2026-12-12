"""Versioned SQLite baseline adoption with pre-change backup.

Background: ``market_store`` has long created its tables with
``CREATE TABLE IF NOT EXISTS`` and recorded schema version 1 in
``schema_migrations`` on first connect. Databases created before (or
outside) that bookkeeping have the tables but no recorded version.

This module makes baseline adoption explicit, repeatable and safe:

1. Peek at the existing database (no writes yet).
2. If the database is newer than this application understands, refuse
   (same error contract ``market_store`` has always had).
3. If it is a legacy database (application tables exist, no version
   recorded), take a consistent online backup via the SQLite backup
   API *before* recording the baseline version.
4. Record version 1 in a transaction. Re-running is a no-op: no new
   backup, no duplicate version rows, no data touched.

Recovery: to roll back a bad baseline adoption, stop the backend and
copy the ``<db>.bak-v<from>-<timestamp>`` file back over the database
file. The backup is a complete, consistent snapshot taken before any
migration write.

Scope: adopted so far are ``market_store`` and ``worker_memory`` (both
share the one ``MARKET_MIND_DB`` file; whichever connects first to a
legacy database backs it up and records v1). The remaining modules
that create their own tables (workspace, auth, …) keep their existing
idempotent DDL for now; adopting them is tracked as follow-up work in
``docs/REPOSITORY_REMEDIATION_REPORT.md``. Nothing here drops or
rewrites existing tables or rows.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import sqlite_tuning

BASELINE_VERSION = 1
# v2 provider lifecycle events, v3 provider_symbol column, v4 observation-
# identity rebuild — all applied by market_store's own migration blocks;
# ensure_baseline only records the v1 baseline and must accept any
# already-migrated supported version without rejecting it.
SUPPORTED_MAX_VERSION = 4

_SCHEMA_MIGRATIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
)
"""


def _existing_tables(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row[0] for row in rows}


def _recorded_version(connection: sqlite3.Connection) -> int:
    if "schema_migrations" not in _existing_tables(connection):
        return 0
    row = connection.execute(
        "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
    ).fetchone()
    return int(row[0])


def backup_database(path: Path, *, from_version: int) -> Path:
    """Take a consistent online backup next to ``path``; return its path."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    backup_path = path.with_name(f"{path.name}.bak-v{from_version}-{stamp}")
    source = sqlite_tuning.connect(path, timeout=10)
    try:
        # Via the tuned factory like every other file database in the app
        # (test_sqlite_tuning enforces no raw sqlite3.connect bypasses).
        destination = sqlite_tuning.connect(backup_path, timeout=10)
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()
    return backup_path


def ensure_baseline(path: Path, *, legacy_tables: tuple[str, ...] = ("market_bars",)) -> dict:
    """Adopt/record schema baseline for the database at ``path``.

    Returns a small status dict: ``version``, ``adopted`` (True when this
    call recorded the baseline), and ``backup_path`` (set only when a
    legacy database was backed up before adoption).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    existed = path.is_file() and path.stat().st_size > 0
    connection = sqlite_tuning.connect(path, timeout=10)
    try:
        version = _recorded_version(connection)
        if version > SUPPORTED_MAX_VERSION:
            raise sqlite3.DatabaseError(
                "database_schema_version_is_newer_than_this_application"
            )
        if BASELINE_VERSION <= version <= SUPPORTED_MAX_VERSION:
            return {"version": version, "adopted": False, "backup_path": None}

        backup_path: Path | None = None
        if existed and version == 0:
            tables = _existing_tables(connection)
            if any(table in tables for table in legacy_tables):
                # Legacy database with live tables but no recorded version:
                # snapshot before the first migration write.
                connection.close()
                backup_path = backup_database(path, from_version=version)
                connection = sqlite_tuning.connect(path, timeout=10)

        with connection:
            connection.execute(_SCHEMA_MIGRATIONS_DDL)
            connection.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (BASELINE_VERSION, datetime.now(timezone.utc).isoformat()),
            )
        return {"version": BASELINE_VERSION, "adopted": True, "backup_path": backup_path}
    finally:
        connection.close()


__all__ = [
    "BASELINE_VERSION",
    "SUPPORTED_MAX_VERSION",
    "backup_database",
    "ensure_baseline",
]
