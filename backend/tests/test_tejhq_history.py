"""Unittests for the TejHQ historical pipeline (stdlib unittest runner).

Runs under the repository's unittest discovery; no third-party test deps.
Covers retrieval/pagination/retry, validation (gaps reported, not filled;
duplicates collapsed; OHLCV and volume violations), corporate-action
reporting, storage provenance through the existing market_bars schema, and
the bhavcopy fallback / unavailable path without fabricating bars.
"""
from __future__ import annotations

import json
import os
import unittest
from datetime import date, datetime, timezone
from urllib.error import URLError

from app import tejhq_history as th
from app.market_data import DataStatus


def _row(day: str, close: float = 100.0, volume: float = 1000.0) -> dict:
    return {
        "date": day,
        "open": close - 1,
        "high": close + 2,
        "low": close - 2,
        "close": close,
        "last": close,
        "prev_close": close - 1,
        "volume": volume,
        "turnover": close * volume,
        "trades": 10,
    }


def _payload(*bars: dict) -> dict:
    return {"data": list(bars)}


class FakeCursor:
    def __init__(self, connection: "FakeConnection") -> None:
        self.connection = connection

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.connection.executed.append((sql, params))

    def executemany(self, sql, rows):
        self.connection.executemany_rows.extend(rows)

    def fetchall(self):
        return []


class FakeConnection:
    def __init__(self) -> None:
        self.executed: list[tuple[str, tuple | None]] = []
        self.executemany_rows: list[tuple] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return FakeCursor(self)


def _fake_connect(connection: FakeConnection):
    return lambda *args, **kwargs: connection


class TejHQRetrievalTests(unittest.TestCase):
    def test_pagination_continues_after_capped_page(self):
        calls: list[str] = []

        def fake_get_json(url, **kwargs):
            calls.append(url)
            if len(calls) == 1:
                return _payload(*[_row("2024-02-27", close=200 + index) for index in range(5000)])
            return _payload(_row("2024-02-28", close=201), _row("2024-03-01", close=202))

        original = th._get_json
        th._get_json = fake_get_json
        try:
            bars = th.fetch_tejhq_ohlcv("RELIANCE", date(2024, 1, 1), date(2024, 3, 1))
        finally:
            th._get_json = original
        self.assertEqual(len(bars), 5002)
        self.assertIn("from=2024-02-28", calls[1])

    def test_retry_transient_failure_then_success(self):
        attempts = {"n": 0}

        class FlakyResponse:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                attempts["n"] += 1
                if attempts["n"] == 1:
                    raise URLError("temporary")
                return json.dumps(_payload(_row("2024-01-01"))).encode()

        original_urlopen = th.urlopen
        original_sleep = th.time.sleep
        th.urlopen = lambda *args, **kwargs: FlakyResponse()
        th.time.sleep = lambda _seconds: None
        try:
            bars = th.fetch_tejhq_ohlcv("TCS", date(2024, 1, 1), date(2024, 1, 31))
        finally:
            th.urlopen = original_urlopen
            th.time.sleep = original_sleep
        self.assertEqual(len(bars), 1)
        self.assertEqual(attempts["n"], 2)


class TejHQValidationTests(unittest.TestCase):
    def test_missing_dates_reported_not_filled(self):
        bars = [
            th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100),
            th.HistoryBar("2024-01-03", 101, 103, 100, 102, 100),
        ]
        report = th.validate_history_bars(bars, expected_start=date(2024, 1, 1), expected_end=date(2024, 1, 3))
        self.assertTrue(report["valid"])
        self.assertEqual(report["missing_calendar_dates_count"], 1)
        self.assertEqual(report["missing_calendar_dates_sample"], ["2024-01-02"])
        self.assertEqual(report["bar_count"], 2)

    def test_ohlcv_and_volume_violations(self):
        bars = [
            th.HistoryBar("2024-01-01", 100, 90, 95, 100, 100),
            th.HistoryBar("2024-01-02", 100, 110, 90, 95, 100),
            th.HistoryBar("2024-01-03", 100, 110, 90, 100, -5),
        ]
        report = th.validate_history_bars(bars, expected_start=date(2024, 1, 1), expected_end=date(2024, 1, 3))
        self.assertFalse(report["valid"])
        self.assertEqual(report["ohlcv_issue_count"], 2)
        self.assertEqual(report["volume_issue_count"], 1)

    def test_duplicates_collapsed_actions_reported(self):
        bars = [
            th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100),
            th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100),
            th.HistoryBar("2024-01-02", 101, 103, 100, 102, 100),
        ]
        actions = [{"ex_date": "2024-01-02", "type": "dividend", "cash_amount": 2}]
        report = th.validate_history_bars(
            bars, expected_start=date(2024, 1, 1), expected_end=date(2024, 1, 2), actions=actions
        )
        self.assertEqual(report["duplicate_dates_removed"], 1)
        self.assertEqual(report["bar_count"], 2)
        self.assertEqual(report["corporate_actions_count"], 1)
        self.assertFalse(report["prices_adjusted"])
        self.assertTrue(any("corporate action" in warning for warning in report["warnings"]))


class TejHQStorageTests(unittest.TestCase):
    def test_store_provenance_through_market_bars(self):
        connection = FakeConnection()
        original_env = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = "postgresql://test/test"
        try:
            result = th.store_history_bars(
                "RELIANCE",
                [th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100)],
                source="tejhq",
                connect=_fake_connect(connection),
                retrieved_at=datetime(2026, 12, 17, tzinfo=timezone.utc),
            )
        finally:
            if original_env is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = original_env
        self.assertEqual(result["storage"], "postgres")
        self.assertEqual(result["stored"], 1)
        row = connection.executemany_rows[0]
        self.assertEqual(row[0], "RELIANCE")
        self.assertEqual(row[1], "1d")
        self.assertEqual(row[8], DataStatus.HISTORICAL.value)
        self.assertEqual(row[9], "tejhq")
        audit_sql, audit_params = connection.executed[-1]
        self.assertIn("market_ingestion_audit_events", audit_sql)
        self.assertEqual(audit_params[0], "market_data_batch_stored")
        self.assertEqual(audit_params[3], "tejhq")

    def test_unavailable_database_is_reported_not_faked(self):
        def broken(*args, **kwargs):
            raise RuntimeError("postgres_not_configured")

        result = th.store_history_bars(
            "RELIANCE",
            [th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100)],
            source="tejhq",
            connect=broken,
        )
        self.assertEqual(result["storage"], "unavailable")
        self.assertEqual(result["stored"], 0)


class TejHQFallbackTests(unittest.TestCase):
    def test_bhavcopy_fallback_when_primary_fails(self):
        connection = FakeConnection()
        original_env = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = "postgresql://test/test"
        primary = th.fetch_tejhq_ohlcv
        fallback = th.fetch_bhavcopy_history
        actions = th.fetch_corporate_actions

        def unavailable(*args, **kwargs):
            raise th.TejHQError("upstream 503")

        th.fetch_tejhq_ohlcv = unavailable
        th.fetch_bhavcopy_history = lambda *args, **kwargs: [
            th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100)
        ]
        th.fetch_corporate_actions = lambda *args, **kwargs: ([], None)
        try:
            result = th.fetch_history(
                ["RELIANCE"], date(2024, 1, 1), date(2024, 1, 31), connect=_fake_connect(connection)
            )
        finally:
            th.fetch_tejhq_ohlcv = primary
            th.fetch_bhavcopy_history = fallback
            th.fetch_corporate_actions = actions
            if original_env is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = original_env
        symbol = result["symbols"][0]
        self.assertTrue(symbol["fallback_used"])
        self.assertEqual(symbol["source"], "nse_bhavcopy")
        self.assertEqual(symbol["coverage"]["bar_count"], 1)
        self.assertEqual(symbol["storage"]["storage"], "postgres")

    def test_unavailable_when_both_sources_fail(self):
        primary = th.fetch_tejhq_ohlcv
        fallback = th.fetch_bhavcopy_history
        actions = th.fetch_corporate_actions

        def boom(*args, **kwargs):
            raise th.TejHQError("unreachable")

        th.fetch_tejhq_ohlcv = boom
        th.fetch_bhavcopy_history = boom
        th.fetch_corporate_actions = lambda *args, **kwargs: ([], None)
        try:
            result = th.fetch_history(["NOPE"], date(2024, 1, 1), date(2024, 1, 31))
        finally:
            th.fetch_tejhq_ohlcv = primary
            th.fetch_bhavcopy_history = fallback
            th.fetch_corporate_actions = actions
        symbol = result["symbols"][0]
        self.assertEqual(symbol["coverage"]["bar_count"], 0)
        self.assertEqual(result["unavailable_symbols"], ["NOPE"])
        self.assertEqual(symbol["storage"]["storage"], "unavailable")


if __name__ == "__main__":
    unittest.main()