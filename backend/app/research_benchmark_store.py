"""SQLite persistence for deterministic offline research benchmark records."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app.research_benchmark_record import serialize_benchmark_record
from . import sqlite_tuning


_SCHEMA = """
CREATE TABLE IF NOT EXISTS research_benchmark_records (
    record_id TEXT PRIMARY KEY,
    benchmark_id TEXT NOT NULL,
    schema_version INTEGER NOT NULL,
    record_json TEXT NOT NULL
);

-- Protect archived records against accidental in-app mutation. A database
-- owner can still alter schema, so retrieval-time hashes remain necessary.
CREATE TRIGGER IF NOT EXISTS research_benchmark_records_no_update
BEFORE UPDATE ON research_benchmark_records
BEGIN
    SELECT RAISE(ABORT, 'research benchmark records are append-only');
END;

CREATE TRIGGER IF NOT EXISTS research_benchmark_records_no_delete
BEFORE DELETE ON research_benchmark_records
BEGIN
    SELECT RAISE(ABORT, 'research benchmark records are append-only');
END;

-- INSERT OR REPLACE can otherwise bypass the UPDATE/DELETE guards when
-- recursive triggers are disabled. Reject an existing content-derived ID first.
CREATE TRIGGER IF NOT EXISTS research_benchmark_records_no_duplicate_insert
BEFORE INSERT ON research_benchmark_records
WHEN EXISTS (
    SELECT 1 FROM research_benchmark_records WHERE record_id = NEW.record_id
)
BEGIN
    SELECT RAISE(ABORT, 'research benchmark records are append-only');
END;
"""


class BenchmarkRecordStore:
    """Small local archive; identical records are idempotent on insertion."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        # SQLite creates a separate database for every new ":memory:" connection.
        # Keep one connection alive so saves remain visible to later reads.
        self._memory_connection = (
            sqlite_tuning.connect(":memory:") if self.database_path == ":memory:" else None
        )
        self._closed = False
        if self.database_path != ":memory:":
            Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)

    def close(self) -> None:
        """Release the retained in-memory connection; safe to call repeatedly."""
        if self._closed:
            return
        if self._memory_connection is not None:
            self._memory_connection.close()
            self._memory_connection = None
        self._closed = True

    def __enter__(self) -> "BenchmarkRecordStore":
        if self._closed:
            raise RuntimeError("benchmark record store is closed")
        return self

    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> None:
        self.close()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection, closing file-backed connections after each use.

        The in-memory connection is intentionally retained for the store lifetime.
        """
        if self._closed:
            raise RuntimeError("benchmark record store is closed")
        if self._memory_connection is not None:
            connection = self._memory_connection
            connection.row_factory = sqlite3.Row
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            return
        connection = sqlite_tuning.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def save(self, benchmark_result: dict[str, Any]) -> str:
        return self.save_many([benchmark_result])[0]

    def save_many(self, benchmark_results: list[dict[str, Any]]) -> list[str]:
        """Atomically archive a non-empty batch; identical records remain idempotent."""
        if not isinstance(benchmark_results, list) or not benchmark_results:
            raise ValueError("benchmark_results must be a non-empty list")
        rows = []
        record_ids = []
        for result in benchmark_results:
            record_json = serialize_benchmark_record(result)
            record = json.loads(record_json)
            rows.append((
                record["record_id"], record["benchmark_id"],
                record["record_schema_version"], record_json,
            ))
            record_ids.append(record["record_id"])
        with self._connect() as connection:
            # Append-only semantics (combined #134/#135): identical re-saves
            # stay idempotent by filtering them out before INSERT (the
            # no-duplicate-insert trigger rejects any duplicate ID), while
            # the same ID with different content is a collision error.
            to_insert = []
            seen_in_batch: dict[str, str] = {}
            for record_id, _benchmark_id, _schema_version, record_json in rows:
                if record_id in seen_in_batch:
                    if seen_in_batch[record_id] != record_json:
                        raise ValueError("benchmark record ID collision with different content")
                    continue
                seen_in_batch[record_id] = record_json
                existing = connection.execute(
                    "SELECT record_json FROM research_benchmark_records WHERE record_id = ?",
                    (record_id,),
                ).fetchone()
                if existing is not None:
                    if existing["record_json"] != record_json:
                        raise ValueError("benchmark record ID collision with different content")
                    continue
                to_insert.append((record_id, _benchmark_id, _schema_version, record_json))
            if to_insert:
                connection.executemany(
                    """INSERT INTO research_benchmark_records
                       (record_id, benchmark_id, schema_version, record_json)
                       VALUES (?, ?, ?, ?)""",
                    to_insert,
                )
        return record_ids

    def get(self, record_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT record_id, benchmark_id, schema_version, record_json FROM research_benchmark_records WHERE record_id = ?",
                (record_id,),
            ).fetchone()
        if row is None:
            return None
        try:
            record = json.loads(row["record_json"])
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("stored benchmark record is not valid JSON") from exc
        if not isinstance(record, dict):
            raise ValueError("stored benchmark record must be an object")
        if record.get("record_id") != row["record_id"]:
            raise ValueError("stored record ID does not match database index")
        if record.get("benchmark_id") != row["benchmark_id"]:
            raise ValueError("stored benchmark ID does not match database index")
        if record.get("record_schema_version") != row["schema_version"]:
            raise ValueError("stored schema version does not match database index")
        # Recompute the content-derived ID from the stored result. Checking only
        # SQLite index fields would miss edits to nested benchmark payloads.
        try:
            expected_record = json.loads(serialize_benchmark_record(record["result"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("stored benchmark record cannot be re-verified") from exc
        if expected_record != record:
            raise ValueError("stored benchmark record content does not match its record ID")
        return record

    def list_records(self, *, limit: int = 50) -> list[dict[str, Any]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500")
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT record_id, benchmark_id, schema_version
                   FROM research_benchmark_records
                   ORDER BY rowid DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]
