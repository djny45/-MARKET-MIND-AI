"""Schema-baseline adoption: fresh, legacy, repeat and too-new databases.

Building on docs/REPOSITORY_REMEDIATION_REPORT.md (P2 database items):
adoption must be repeatable, must back up a legacy database before the
first migration write, must preserve existing rows, and must refuse a
database newer than this application understands.
"""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import db_migrations, market_store


LEGACY_DDL = """
CREATE TABLE market_bars (
    symbol TEXT NOT NULL, interval TEXT NOT NULL, timestamp TEXT NOT NULL,
    open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
    volume REAL NOT NULL, status TEXT NOT NULL, source TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    PRIMARY KEY (symbol, interval, timestamp, source)
)
"""

LEGACY_ROW = (
    "BTCUSD", "1d", "2026-01-01T00:00:00+00:00", 100.0, 110.0, 95.0, 105.0,
    42.0, "historical", "legacy-fixture", "2026-01-02T00:00:00+00:00",
)


def create_legacy_db(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute(LEGACY_DDL)
        connection.execute(
            "INSERT INTO market_bars VALUES (?,?,?,?,?,?,?,?,?,?,?)", LEGACY_ROW
        )
        connection.commit()
    finally:
        connection.close()


def read_rows(path: Path) -> list[tuple]:
    connection = sqlite3.connect(path)
    try:
        return connection.execute("SELECT * FROM market_bars ORDER BY timestamp").fetchall()
    finally:
        connection.close()


def recorded_versions(path: Path) -> list[int]:
    connection = sqlite3.connect(path)
    try:
        return [
            row[0]
            for row in connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            )
        ]
    finally:
        connection.close()


class DbMigrationBaselineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "market.sqlite"

    def tearDown(self):
        self.temp.cleanup()

    def backups(self) -> list[Path]:
        return sorted(self.db.parent.glob("market.sqlite.bak-v*"))

    def test_fresh_database_adopts_baseline_without_backup(self):
        result = db_migrations.ensure_baseline(self.db)
        self.assertTrue(result["adopted"])
        self.assertEqual(result["version"], 1)
        self.assertIsNone(result["backup_path"])
        self.assertEqual(recorded_versions(self.db), [1])
        self.assertEqual(self.backups(), [])

    def test_legacy_database_is_backed_up_and_rows_preserved(self):
        create_legacy_db(self.db)
        result = db_migrations.ensure_baseline(self.db)
        self.assertTrue(result["adopted"])
        self.assertIsNotNone(result["backup_path"])
        self.assertTrue(result["backup_path"].is_file())
        self.assertEqual(read_rows(self.db), [LEGACY_ROW])
        # The backup itself contains the pre-migration rows.
        self.assertEqual(read_rows(result["backup_path"]), [LEGACY_ROW])
        self.assertEqual(recorded_versions(self.db), [1])

    def test_repeat_adoption_is_a_noop_without_new_backup(self):
        create_legacy_db(self.db)
        first = db_migrations.ensure_baseline(self.db)
        second = db_migrations.ensure_baseline(self.db)
        self.assertTrue(first["adopted"])
        self.assertFalse(second["adopted"])
        self.assertIsNone(second["backup_path"])
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(recorded_versions(self.db), [1])
        self.assertEqual(read_rows(self.db), [LEGACY_ROW])

    def test_supported_v2_database_is_accepted_without_backup(self):
        """Databases migrated to v2 by market_store must not be rejected
        by the v1 baseline guard on subsequent connects."""
        create_legacy_db(self.db)
        connection = sqlite3.connect(self.db)
        try:
            connection.execute(
                "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            connection.execute("INSERT INTO schema_migrations VALUES (1, '2026-01-01T00:00:00+00:00')")
            connection.execute("INSERT INTO schema_migrations VALUES (2, '2026-01-02T00:00:00+00:00')")
            connection.commit()
        finally:
            connection.close()
        result = db_migrations.ensure_baseline(self.db)
        self.assertEqual(result["version"], 2)
        self.assertFalse(result["adopted"])
        self.assertIsNone(result["backup_path"])
        self.assertEqual(self.backups(), [])

    def test_newer_schema_version_is_refused_without_changes(self):
        create_legacy_db(self.db)
        connection = sqlite3.connect(self.db)
        try:
            connection.execute(
                "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            connection.execute("INSERT INTO schema_migrations VALUES (99, '2099-01-01T00:00:00+00:00')")
            connection.commit()
        finally:
            connection.close()
        with self.assertRaises(sqlite3.DatabaseError):
            db_migrations.ensure_baseline(self.db)
        self.assertEqual(recorded_versions(self.db), [99])
        self.assertEqual(read_rows(self.db), [LEGACY_ROW])
        self.assertEqual(self.backups(), [])

    def test_worker_memory_connect_adopts_legacy_database(self):
        """Shared-file adoption: worker_memory-first legacy DBs get backed up."""
        connection = sqlite3.connect(self.db)
        try:
            connection.execute("""
                CREATE TABLE worker_memory (
                    memory_id TEXT PRIMARY KEY, worker_id TEXT NOT NULL,
                    memory_type TEXT NOT NULL, created_at TEXT NOT NULL,
                    source_refs_json TEXT NOT NULL, quality_status TEXT NOT NULL,
                    content_json TEXT NOT NULL
                )
            """)
            connection.execute(
                "INSERT INTO worker_memory VALUES (?,?,?,?,?,?,?)",
                ("m1", "worker_001", "observation", "2026-01-01T00:00:00+00:00",
                 "[]", "unverified", '{"note": "legacy"}'),
            )
            connection.commit()
        finally:
            connection.close()

        import os
        from unittest.mock import patch

        from app import worker_memory

        with patch.dict(os.environ, {"MARKET_MIND_DB": str(self.db)}):
            db = worker_memory._connect()
            try:
                rows = db.execute("SELECT memory_id FROM worker_memory").fetchall()
            finally:
                db.close()
        self.assertEqual([row[0] for row in rows], ["m1"])
        self.assertEqual(recorded_versions(self.db), [1])
        self.assertEqual(len(self.backups()), 1)

    def test_market_store_connect_adopts_legacy_database(self):
        """End-to-end: the store path triggers adoption + backup automatically."""
        create_legacy_db(self.db)
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"MARKET_MIND_DB": str(self.db)}):
            with market_store._connect() as connection:
                rows = connection.execute("SELECT symbol FROM market_bars").fetchall()
        self.assertEqual([row[0] for row in rows], ["BTCUSD"])
        # v1 baseline + v2 lifecycle + v3 provider_symbol + v4 rebuild.
        self.assertEqual(recorded_versions(self.db), [1, 2, 3, 4])
        self.assertEqual(len(self.backups()), 1)


if __name__ == "__main__":
    unittest.main()
