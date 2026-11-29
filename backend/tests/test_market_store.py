import os
import tempfile
import unittest
from unittest.mock import patch

from app.market_data import SyntheticFixtureAdapter
from app.market_store import get_audit_events, get_bars, get_data_lineage, get_market_overview, store_batch


class MarketStoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_store_and_read_preserves_provenance_and_order(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(directory, "test.sqlite")}):
                batch = await SyntheticFixtureAdapter().get_bars("btcusd", "1d", 4)
                reversed_batch = batch.model_copy(update={"bars": list(reversed(batch.bars))})
                result = store_batch(reversed_batch)
                self.assertEqual(result["stored"], 4)
                self.assertEqual(result["ordering"], "chronological")
                self.assertEqual(result["duplicate_timestamps"], 0)
                self.assertIsNotNone(result["first_timestamp"])
                self.assertIsNotNone(result["last_timestamp"])
                saved = get_bars("BTCUSD", "1d", 10)
                self.assertEqual(saved["count"], 4)
                self.assertEqual(saved["bars"][0]["status"], "synthetic")
                self.assertEqual(saved["bars"][0]["source"], "synthetic-fixture")
                self.assertEqual(
                    [bar["timestamp"] for bar in saved["bars"]],
                    sorted(bar["timestamp"] for bar in saved["bars"]),
                )

    async def test_upsert_is_idempotent_for_same_source_and_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(directory, "test.sqlite")}):
                batch = await SyntheticFixtureAdapter().get_bars("ETHUSD", "1d", 2)
                store_batch(batch)
                store_batch(batch)
                self.assertEqual(get_bars("ETHUSD", "1d")["count"], 2)

    async def test_store_batch_writes_audit_event_and_lineage(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(directory, "test.sqlite")}):
                batch = await SyntheticFixtureAdapter().get_bars("btcusd", "1d", 3)
                store_batch(batch)
                events = get_audit_events("BTCUSD", "1d", 10)
                self.assertEqual(events["count"], 1)
                event = events["events"][0]
                self.assertEqual(event["event_type"], "market_data_batch_stored")
                self.assertEqual(event["source"], "synthetic-fixture")
                self.assertEqual(event["observation_count"], 3)
                self.assertNotIn("close", event)
                lineage = get_data_lineage("BTCUSD", "1d")
                self.assertEqual(lineage["observation_count"], 3)
                self.assertEqual(lineage["lineage"][0]["source"], "synthetic-fixture")
                self.assertEqual(lineage["lineage"][0]["status"], "synthetic")

    async def test_each_successful_batch_is_audited_even_for_idempotent_upsert(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(directory, "test.sqlite")}):
                batch = await SyntheticFixtureAdapter().get_bars("ETHUSD", "1d", 2)
                store_batch(batch)
                store_batch(batch)
                self.assertEqual(get_audit_events("ETHUSD", "1d")["count"], 2)
                self.assertEqual(get_bars("ETHUSD", "1d")["count"], 2)

    def test_existing_database_receives_schema_migration_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            database = os.path.join(directory, "existing.sqlite")
            with patch.dict(os.environ, {"MARKET_MIND_DB": database}):
                get_bars("BTCUSD", "1d")
                import sqlite3
                with sqlite3.connect(database) as connection:
                    version = connection.execute(
                        "SELECT MAX(version) FROM schema_migrations"
                    ).fetchone()[0]
                self.assertEqual(version, 3)

    async def test_local_market_overview_summarizes_stored_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(directory, "test.sqlite")}):
                btc = await SyntheticFixtureAdapter().get_bars("BTCUSD", "1d", 3)
                eth = await SyntheticFixtureAdapter().get_bars("ETHUSD", "1h", 2)
                store_batch(btc)
                store_batch(eth)
                overview = get_market_overview()
                self.assertEqual(overview["status"], "stored_data_overview")
                self.assertEqual(overview["instrument_interval_count"], 2)
                btc_row = next(item for item in overview["coverage"] if item["symbol"] == "BTCUSD")
                self.assertEqual(btc_row["observation_count"], 3)
                self.assertEqual(btc_row["statuses"], ["synthetic"])
                self.assertIn("not a live quote", overview["data_note"])


    async def test_store_and_read_preserves_provider_symbol(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(directory, "test.sqlite")}):
                batch = await SyntheticFixtureAdapter().get_bars("XAGUSD", "1d", 2)
                batch = batch.model_copy(update={"provider_symbol": "SI=F"})
                store_batch(batch)
                saved = get_bars("XAGUSD", "1d", 10)
                self.assertEqual(saved["count"], 2)
                self.assertEqual({bar["provider_symbol"] for bar in saved["bars"]}, {"SI=F"})
                lineage = get_data_lineage("XAGUSD", "1d")
                self.assertEqual(lineage["lineage"][0]["provider_symbol"], "SI=F")

    def test_existing_v1_database_migrates_provider_symbol_and_preserves_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            database = os.path.join(directory, "existing.sqlite")
            import sqlite3
            with sqlite3.connect(database) as connection:
                connection.execute("""
                    CREATE TABLE market_bars (
                        symbol TEXT NOT NULL, interval TEXT NOT NULL, timestamp TEXT NOT NULL,
                        open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL,
                        close REAL NOT NULL, volume REAL NOT NULL, status TEXT NOT NULL,
                        source TEXT NOT NULL, retrieved_at TEXT NOT NULL,
                        PRIMARY KEY (symbol, interval, timestamp, source)
                    )
                """)
                connection.execute("""
                    CREATE TABLE schema_migrations (
                        version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL
                    )
                """)
                connection.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (1, '2026-01-01T00:00:00+00:00')"
                )
                connection.execute("""
                    INSERT INTO market_bars (
                        symbol, interval, timestamp, open, high, low, close, volume,
                        status, source, retrieved_at
                    ) VALUES ('XAGUSD', '1d', '2026-01-01T00:00:00+00:00',
                              10, 11, 9, 10.5, 100, 'historical',
                              'yahoo-finance-chart', '2026-01-02T00:00:00+00:00')
                """)
            with patch.dict(os.environ, {"MARKET_MIND_DB": database}):
                saved = get_bars("XAGUSD", "1d")
            with sqlite3.connect(database) as connection:
                columns = {row[1] for row in connection.execute("PRAGMA table_info(market_bars)")}
                version = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            self.assertIn("provider_symbol", columns)
            self.assertEqual(version, 3)
            self.assertEqual(saved["count"], 1)
            self.assertEqual(saved["bars"][0]["close"], 10.5)
            self.assertEqual(saved["bars"][0]["provider_symbol"], "")

    def test_v2_migration_recovers_stale_staging_table_and_preserves_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            database = os.path.join(directory, "existing-v2.sqlite")
            import sqlite3
            with sqlite3.connect(database) as connection:
                connection.execute("""
                    CREATE TABLE market_bars (
                        symbol TEXT NOT NULL, interval TEXT NOT NULL, timestamp TEXT NOT NULL,
                        open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL,
                        close REAL NOT NULL, volume REAL NOT NULL, status TEXT NOT NULL,
                        source TEXT NOT NULL, retrieved_at TEXT NOT NULL,
                        provider_symbol TEXT NOT NULL DEFAULT '',
                        PRIMARY KEY (symbol, interval, timestamp, source)
                    )
                """)
                connection.execute("""
                    CREATE TABLE schema_migrations (
                        version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL
                    )
                """)
                connection.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (2, '2026-01-01T00:00:00+00:00')"
                )
                connection.execute("""
                    INSERT INTO market_bars (
                        symbol, interval, timestamp, open, high, low, close, volume,
                        status, source, retrieved_at, provider_symbol
                    ) VALUES ('XAGUSD', '1d', '2026-01-01T00:00:00+00:00',
                              10, 11, 9, 10.5, 100, 'historical',
                              'yahoo-finance-chart', '2026-01-02T00:00:00+00:00', 'SI=F')
                """)
                # Simulate the orphaned table left by the pre-fix migration.
                connection.execute("CREATE TABLE market_bars_v3 (interrupted INTEGER)")
            with patch.dict(os.environ, {"MARKET_MIND_DB": database}):
                saved = get_bars("XAGUSD", "1d")
            with sqlite3.connect(database) as connection:
                version = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
                staging = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='market_bars_v3'"
                ).fetchone()
                primary_key = [
                    row[1] for row in sorted(
                        (row for row in connection.execute("PRAGMA table_info(market_bars)") if row[5]),
                        key=lambda row: row[5],
                    )
                ]
            self.assertEqual(version, 3)
            self.assertIsNone(staging)
            self.assertEqual(primary_key, ["symbol", "interval", "timestamp", "source", "provider_symbol"])
            self.assertEqual(saved["count"], 1)
            self.assertEqual(saved["bars"][0]["close"], 10.5)
            self.assertEqual(saved["bars"][0]["provider_symbol"], "SI=F")

    async def test_provider_remapping_keeps_same_timestamp_observations(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(directory, "test.sqlite")}):
                original = await SyntheticFixtureAdapter().get_bars("XAGUSD", "1d", 2)
                provider_a = original.model_copy(update={"source": "yahoo-finance-chart", "provider_symbol": "SI=F"})
                provider_b = original.model_copy(update={"source": "yahoo-finance-chart", "provider_symbol": "SILVER=F"})
                store_batch(provider_a)
                store_batch(provider_b)
                saved = get_bars("XAGUSD", "1d", 10)
                self.assertEqual(saved["count"], 4)
                self.assertEqual(
                    {bar["provider_symbol"] for bar in saved["bars"]},
                    {"SI=F", "SILVER=F"},
                )
                lineage = get_data_lineage("XAGUSD", "1d")
                self.assertEqual(
                    {item["provider_symbol"] for item in lineage["lineage"]},
                    {"SI=F", "SILVER=F"},
                )

    def test_unknown_symbol_returns_empty_history(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"MARKET_MIND_DB": os.path.join(directory, "test.sqlite")}):
                result = get_bars("UNKNOWN", "1d")
                self.assertEqual(result["count"], 0)
                self.assertEqual(result["bars"], [])


if __name__ == "__main__":
    unittest.main()
