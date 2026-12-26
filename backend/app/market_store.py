"""SQLite storage for normalized market bars with provenance metadata."""
import hashlib
import json
import math
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import db_migrations, sqlite_tuning

from .market_data import MarketDataBatch


def _database_path() -> Path:
    path = Path(os.getenv("MARKET_MIND_DB", "./data/market_mind.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _connect():
    # Versioned baseline adoption (with pre-change backup for legacy
    # databases) runs before any table DDL. Idempotent and a no-op once
    # version 1 is recorded; see app/db_migrations.py.
    db_migrations.ensure_baseline(_database_path())
    connection = sqlite_tuning.connect(_database_path(), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("""
        CREATE TABLE IF NOT EXISTS market_bars (
            symbol TEXT NOT NULL,
            interval TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            open REAL NOT NULL,
            high REAL NOT NULL,
            low REAL NOT NULL,
            close REAL NOT NULL,
            volume REAL NOT NULL,
            status TEXT NOT NULL,
            source TEXT NOT NULL,
            retrieved_at TEXT NOT NULL,
            provider_symbol TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (symbol, interval, timestamp, source, provider_symbol)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            symbol TEXT NOT NULL,
            interval TEXT NOT NULL,
            source TEXT NOT NULL,
            status TEXT NOT NULL,
            observation_count INTEGER NOT NULL,
            first_timestamp TEXT,
            last_timestamp TEXT,
            occurred_at TEXT NOT NULL
        )
    """)
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_audit_events_scope "
        "ON audit_events(symbol, interval, id DESC)"
    )
    connection.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
    """)
    version = connection.execute(
        "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
    ).fetchone()[0]
    if version > 4:
        connection.close()
        raise sqlite3.DatabaseError("database_schema_version_is_newer_than_this_application")
    if version < 1:
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
            (1, datetime.now(timezone.utc).isoformat()),
        )
        version = 1
    if version < 2:
        # v2: provider lifecycle events (merged #139).
        connection.execute("""
            CREATE TABLE IF NOT EXISTS provider_lifecycle_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL,
                event_id TEXT NOT NULL,
                event_type TEXT NOT NULL CHECK (
                    event_type IN ('connected', 'disconnected', 'heartbeat', 'reconnecting', 'provider_error')
                ),
                event_at TEXT NOT NULL,
                received_at TEXT NOT NULL,
                payload_digest TEXT,
                UNIQUE(provider, event_id)
            )
        """)
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_provider_lifecycle_events_latest "
            "ON provider_lifecycle_events(provider, event_at DESC, received_at DESC, id DESC)"
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
            (2, datetime.now(timezone.utc).isoformat()),
        )
        version = 2
    # v3: provider_symbol column (renumbered from #122's original v2).
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(market_bars)")}
    if "provider_symbol" not in columns:
        connection.execute("ALTER TABLE market_bars ADD COLUMN provider_symbol TEXT")
    if version < 3:
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
            (3, datetime.now(timezone.utc).isoformat()),
        )
        version = 3
    # v4: observation identity includes provider_symbol; rebuild legacy
    # tables so a provider remapping cannot overwrite prior observations.
    # (Renumbered from #122's original v3; savepoint-guarded rebuild.)
    # Schema v3 includes provider_symbol in observation identity. Rebuild
    # legacy tables so a provider remapping cannot overwrite prior observations.
    primary_key = [
        row["name"] for row in sorted(
            (row for row in connection.execute("PRAGMA table_info(market_bars)") if row["pk"]),
            key=lambda row: row["pk"],
        )
    ]
    if version < 4:
        # SAVEPOINT makes the rebuild atomic whether earlier baseline/version
        # inserts have already opened a transaction or not. SQLite DDL is
        # transactional, so an interrupted rebuild cannot leave a committed
        # staging table behind.
        connection.execute("SAVEPOINT schema_v4_migration")
        try:
            if primary_key != ["symbol", "interval", "timestamp", "source", "provider_symbol"]:
                # Recover from a staging table left by older, non-atomic
                # migration attempts. The original table remains authoritative
                # until the copy and swap complete inside this savepoint.
                connection.execute("DROP TABLE IF EXISTS market_bars_v3")
                connection.execute("""
                    CREATE TABLE market_bars_v3 (
                        symbol TEXT NOT NULL, interval TEXT NOT NULL, timestamp TEXT NOT NULL,
                        open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL,
                        close REAL NOT NULL, volume REAL NOT NULL, status TEXT NOT NULL,
                        source TEXT NOT NULL, retrieved_at TEXT NOT NULL,
                        provider_symbol TEXT NOT NULL DEFAULT '',
                        PRIMARY KEY (symbol, interval, timestamp, source, provider_symbol)
                    )
                """)
                connection.execute("""
                    INSERT INTO market_bars_v3 (
                        symbol, interval, timestamp, open, high, low, close, volume,
                        status, source, retrieved_at, provider_symbol
                    )
                    SELECT symbol, interval, timestamp, open, high, low, close, volume,
                           status, source, retrieved_at, COALESCE(provider_symbol, '')
                    FROM market_bars
                """)
                connection.execute("DROP TABLE market_bars")
                connection.execute("ALTER TABLE market_bars_v3 RENAME TO market_bars")
            connection.execute(
                "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (4, datetime.now(timezone.utc).isoformat()),
            )
            connection.execute("RELEASE SAVEPOINT schema_v4_migration")
        except Exception:
            connection.execute("ROLLBACK TO SAVEPOINT schema_v4_migration")
            connection.execute("RELEASE SAVEPOINT schema_v4_migration")
            raise
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_market_bars_lookup "
        "ON market_bars(symbol, interval, timestamp)"
    )
    return connection


def _safe_limit(limit: Any, maximum: int) -> int:
    """Coerce a reader limit to a bounded int; reject bool/non-integral values."""
    if isinstance(limit, bool):
        raise ValueError("limit must be an integer")
    if isinstance(limit, float) and not limit.is_integer():
        raise ValueError("limit must be an integer")
    try:
        value = int(limit)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        raise ValueError("limit must be an integer") from None
    return max(1, min(value, maximum))


def _validate_bars_for_storage(batch: MarketDataBatch) -> tuple[list, int]:
    """Re-validate bars at the persistence boundary; return (unique bars, dup count).

    ``MarketDataBatch`` construction already enforces these invariants, but
    pydantic models are mutable after construction, so the store re-checks
    timezone awareness, finiteness and the OHLC envelope before writing.
    Duplicate timestamps within the batch collapse last-wins (matching the
    upsert semantics) and are counted honestly.
    """
    retrieved = batch.retrieved_at
    if getattr(retrieved, "tzinfo", None) is None or retrieved.utcoffset() is None:
        raise ValueError("retrieved_at must include a timezone")
    by_timestamp: dict = {}
    duplicates = 0
    for bar in batch.bars:
        stamp = bar.timestamp
        if getattr(stamp, "tzinfo", None) is None or stamp.utcoffset() is None:
            raise ValueError("bar timestamps must include a timezone")
        values = (bar.open, bar.high, bar.low, bar.close, bar.volume)
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
            raise ValueError("bar values must be finite numbers")
        open_, high, low, close, volume = values
        if min(open_, high, low, close) <= 0 or volume < 0 or high < max(open_, low, close) or low > min(open_, high, close):
            raise ValueError("bar violates OHLCV envelope (positive prices, high>=max(o,l,c), low<=min(o,h,c), volume>=0)")
        if stamp in by_timestamp:
            duplicates += 1
        by_timestamp[stamp] = bar
    return sorted(by_timestamp.values(), key=lambda b: b.timestamp), duplicates


def store_batch(batch: MarketDataBatch) -> dict:
    """Idempotently upsert a batch; retain source and freshness per observation."""
    ordered_bars, duplicate_timestamps = _validate_bars_for_storage(batch)
    rows = [
        (
            batch.symbol.upper(), batch.interval, bar.timestamp.isoformat(),
            bar.open, bar.high, bar.low, bar.close, bar.volume,
            batch.status.value, batch.source, batch.retrieved_at.isoformat(), batch.provider_symbol or "",
        )
        for bar in ordered_bars
    ]
    provenance_digest = hashlib.sha256(json.dumps({
        "symbol": batch.symbol.upper(), "interval": batch.interval,
        "source": batch.source, "provider_symbol": batch.provider_symbol or "",
        "status": batch.status.value,
        "retrieved_at": batch.retrieved_at.isoformat(),
        "observation_count": len(ordered_bars),
        "first_timestamp": ordered_bars[0].timestamp.isoformat() if ordered_bars else None,
        "last_timestamp": ordered_bars[-1].timestamp.isoformat() if ordered_bars else None,
        "duplicate_timestamps": duplicate_timestamps,
    }, sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()

    with _connect() as connection:
        connection.executemany("""
            INSERT INTO market_bars (
                symbol, interval, timestamp, open, high, low, close, volume,
                status, source, retrieved_at, provider_symbol
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, interval, timestamp, source, provider_symbol) DO UPDATE SET
                open=excluded.open, high=excluded.high, low=excluded.low,
                close=excluded.close, volume=excluded.volume,
                status=excluded.status, retrieved_at=excluded.retrieved_at
        """, rows)
        connection.execute("""
            INSERT INTO audit_events (
                event_type, symbol, interval, source, status, observation_count,
                first_timestamp, last_timestamp, occurred_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            "market_data_batch_stored", batch.symbol.upper(), batch.interval,
            batch.source, batch.status.value, len(rows),
            ordered_bars[0].timestamp.isoformat() if ordered_bars else None,
            ordered_bars[-1].timestamp.isoformat() if ordered_bars else None,
            batch.retrieved_at.isoformat(),
        ))
    return {
        "stored": len(rows),
        "symbol": batch.symbol.upper(),
        "interval": batch.interval,
        "source": batch.source,
        "status": batch.status.value,
        "first_timestamp": ordered_bars[0].timestamp.isoformat() if ordered_bars else None,
        "last_timestamp": ordered_bars[-1].timestamp.isoformat() if ordered_bars else None,
        "ordering": "chronological",
        "duplicate_timestamps": duplicate_timestamps,
        "provenance_digest": provenance_digest,
        "data_note": "Bars are stored chronologically with duplicate timestamps within the batch collapsed (last wins) and counted; source and retrieval metadata are retained.",
    }


def get_bars(symbol: str, interval: str, limit: int = 500) -> dict:
    safe_limit = _safe_limit(limit, 5000)
    with _connect() as connection:
        rows = connection.execute("""
            SELECT timestamp, open, high, low, close, volume,
                   status, source, retrieved_at, provider_symbol
            FROM market_bars
            WHERE symbol=? AND interval=?
            ORDER BY timestamp DESC, source DESC LIMIT ?
        """, (symbol.strip().upper(), interval, safe_limit)).fetchall()
    observations = [dict(row) for row in reversed(rows)]
    sources = sorted({item["source"] for item in observations})
    statuses = sorted({item["status"] for item in observations})
    retrieved_values = [item["retrieved_at"] for item in observations if item.get("retrieved_at")]
    unique_timestamps = {item["timestamp"] for item in observations}
    return {
        "symbol": symbol.strip().upper(),
        "interval": interval,
        "count": len(observations),
        "bars": observations,
        "source": sources[0] if len(sources) == 1 else ("mixed" if sources else None),
        "sources": sources,
        "status": statuses[0] if len(statuses) == 1 else ("mixed" if statuses else None),
        "statuses": statuses,
        "retrieved_at": max(retrieved_values) if retrieved_values else None,
        "source_count": len(sources),
        "timestamp_count": len(unique_timestamps),
        "duplicate_timestamp_observations": len(observations) - len(unique_timestamps),
        "first_timestamp": observations[0]["timestamp"] if observations else None,
        "last_timestamp": observations[-1]["timestamp"] if observations else None,
        "data_note": "Stored observations retain per-bar source, status and retrieval timestamps; freshness is not implied. Multiple sources can contribute separate observations at one timestamp.",
    }



def _disk_min_free_bytes() -> int:
    raw = os.getenv("MARKET_MIND_DISK_MIN_FREE_MB", "").strip()
    try:
        megabytes = int(raw) if raw else 512
    except ValueError:
        megabytes = 512
    return max(1, megabytes) * 1024 * 1024


def _filesystem_identity(path: Path) -> dict:
    """Identify the filesystem that holds ``path`` without exposing the path.

    Readiness must name the volume that is actually short of space (Cloud Shell
    keeps ``/home`` on a small persistent disk while ``/`` lives on a much
    larger overlay). Walk up to the mount point and report it together with the
    device number, so a 503 points an operator at the right filesystem.
    """
    resolved = path.resolve()
    stat = resolved.stat()
    mount_point = resolved
    while mount_point != mount_point.parent:
        parent = mount_point.parent
        try:
            if parent.stat().st_dev != stat.st_dev:
                break
        except OSError:
            break
        mount_point = parent
    return {
        "mount_point": str(mount_point),
        "device": f"{os.major(stat.st_dev)}:{os.minor(stat.st_dev)}",
    }


def storage_headroom() -> dict:
    """Report free space on the database volume without revealing its path.

    Readiness has to be able to say "this host is running out of disk": a full
    volume fails every write while a read-only probe still looks healthy.

    The warning threshold defaults to 512 MiB and the critical threshold to a
    quarter of it (128 MiB); both are reported so an operator can see exactly
    which limit fired. ``filesystem`` names the mount point and device that are
    measured, not the database path.
    """
    target = _database_path().parent
    try:
        filesystem = _filesystem_identity(target)
    except OSError:
        filesystem = {"mount_point": None, "device": None}
    try:
        usage = shutil.disk_usage(target)
    except OSError as exc:
        return {"status": "unknown", "error": type(exc).__name__, "filesystem": filesystem}
    threshold = _disk_min_free_bytes()
    critical_threshold = threshold // 4
    if usage.free < critical_threshold:
        status = "critical"
    elif usage.free < threshold:
        status = "low"
    else:
        status = "ok"
    return {
        "status": status,
        "free_bytes": usage.free,
        "used_bytes": usage.used,
        "total_bytes": usage.total,
        "used_percent": round(usage.used / usage.total * 100, 1) if usage.total else None,
        "threshold_bytes": threshold,
        "critical_threshold_bytes": critical_threshold,
        "filesystem": filesystem,
    }


def database_readiness() -> dict:
    """Check SQLite connectivity, schema availability and write ability."""
    try:
        with closing(_connect()) as connection:
            with connection:
                connection.execute("SELECT 1").fetchone()
                table = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='market_bars'"
                ).fetchone()
                schema_version = connection.execute(
                    "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
                ).fetchone()[0]
            # A read-only mount or a full volume still answers SELECTs, so probe
            # the write lock too: it is what ingestion and auth actually need.
            writable = True
            try:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("ROLLBACK")
            except sqlite3.Error:
                writable = False
        return {
            "status": "ready" if table and writable else "not_ready",
            "reachable": True,
            "writable": writable,
            "market_bars_schema": bool(table),
            "schema_version": schema_version,
        }
    except (sqlite3.Error, OSError) as exc:
        return {
            "status": "not_ready",
            "reachable": False,
            "writable": False,
            "market_bars_schema": False,
            "error": type(exc).__name__,
        }


def get_audit_events(symbol: str | None = None, interval: str | None = None,
                     limit: int = 100) -> dict:
    """Return recent batch-ingestion audit events; never includes raw price data."""
    safe_limit = _safe_limit(limit, 500)
    clauses = []
    parameters = []
    if symbol:
        clauses.append("symbol=?")
        parameters.append(symbol.strip().upper())
    if interval:
        clauses.append("interval=?")
        parameters.append(interval.strip())
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with _connect() as connection:
        rows = connection.execute(
            "SELECT id, event_type, symbol, interval, source, status, "
            "observation_count, first_timestamp, last_timestamp, occurred_at "
            "FROM audit_events" + where + " ORDER BY id DESC LIMIT ?",
            (*parameters, safe_limit),
        ).fetchall()
    return {
        "count": len(rows),
        "events": [dict(row) for row in rows],
        "limit": safe_limit,
        "data_note": "Audit events record batch-ingestion metadata only; they do not prove provider authenticity or user identity.",
    }


def get_data_lineage(symbol: str, interval: str, limit: int = 5000) -> dict:
    """Summarize stored observations by source and status for a symbol/interval."""
    safe_limit = _safe_limit(limit, 5000)
    with _connect() as connection:
        rows = connection.execute("""
            SELECT source, provider_symbol, status, COUNT(*) AS observation_count,
                   MIN(timestamp) AS first_timestamp,
                   MAX(timestamp) AS last_timestamp,
                   MAX(retrieved_at) AS latest_retrieval
            FROM (
                SELECT source, provider_symbol, status, timestamp, retrieved_at
                FROM market_bars
                WHERE symbol=? AND interval=?
                ORDER BY timestamp DESC
                LIMIT ?
            )
            GROUP BY source, provider_symbol, status
            ORDER BY source, provider_symbol, status
        """, (symbol.strip().upper(), interval, safe_limit)).fetchall()
    entries = [dict(row) for row in rows]
    return {
        "symbol": symbol.strip().upper(),
        "interval": interval,
        "observation_count": sum(item["observation_count"] for item in entries),
        "lineage": entries,
        "limit": safe_limit,
        "data_note": "Lineage is derived from stored observation metadata; it does not authenticate providers or establish freshness.",
    }


def get_market_overview(limit: int = 200) -> dict:
    """Summarize local stored-data coverage; this is not a live market overview."""
    safe_limit = _safe_limit(limit, 500)
    with _connect() as connection:
        rows = connection.execute("""
            SELECT symbol, interval,
                   COUNT(*) AS observation_count,
                   COUNT(DISTINCT timestamp) AS distinct_timestamp_count,
                   COUNT(DISTINCT source) AS source_count,
                   GROUP_CONCAT(DISTINCT source) AS sources,
                   GROUP_CONCAT(DISTINCT status) AS statuses,
                   MIN(timestamp) AS first_timestamp,
                   MAX(timestamp) AS last_timestamp,
                   MAX(retrieved_at) AS latest_retrieval
            FROM market_bars
            GROUP BY symbol, interval
            ORDER BY symbol, interval
            LIMIT ?
        """, (safe_limit,)).fetchall()
    coverage = []
    for row in rows:
        item = dict(row)
        item["sources"] = sorted(item["sources"].split(",")) if item["sources"] else []
        item["statuses"] = sorted(item["statuses"].split(",")) if item["statuses"] else []
        coverage.append(item)
    return {
        "status": "stored_data_overview",
        "instrument_interval_count": len(coverage),
        "coverage": coverage,
        "limit": safe_limit,
        "data_note": "This view summarizes locally stored observations only. It is not a live quote, complete universe, market-wide ranking, or freshness guarantee.",
    }
