"""Tests for the TejHQ historical pipeline: retrieval, validation, fallback, persistence."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from urllib.error import URLError

import pytest

from app import tejhq_history as th
from app.market_data import DataStatus, MarketDataBatch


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


def _fake_connect(connection: FakeConnection | None = None):
    target = connection if connection is not None else FakeConnection()
    return lambda *args, **kwargs: target


def test_fetch_parses_rows_and_paginates_when_capped(monkeypatch):
    calls: list[str] = []

    def fake_get_json(url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            # Simulate an API response capped at 5000 rows.
            return _payload(*[_row("2024-02-27", close=200 + index) for index in range(5000)])
        return _payload(_row("2024-02-28", close=201), _row("2024-03-01", close=202))

    monkeypatch.setattr(th, "_get_json", fake_get_json)
    bars = th.fetch_tejhq_ohlcv("RELIANCE", date(2024, 1, 1), date(2024, 3, 1))
    assert len(bars) == 5002
    assert "from=2024-02-28" in calls[1]  # continuation after the capped page


def test_fetch_retries_transient_failures(monkeypatch):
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

    monkeypatch.setattr(th, "urlopen", lambda *args, **kwargs: FlakyResponse())
    monkeypatch.setattr(th.time, "sleep", lambda _seconds: None)
    bars = th.fetch_tejhq_ohlcv("TCS", date(2024, 1, 1), date(2024, 1, 31))
    assert len(bars) == 1
    assert attempts["n"] == 2


def test_validation_reports_missing_dates_without_filling():
    bars = [
        th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100),
        th.HistoryBar("2024-01-03", 101, 103, 100, 102, 100),
    ]
    report = th.validate_history_bars(bars, expected_start=date(2024, 1, 1), expected_end=date(2024, 1, 3))
    assert report["valid"] is True
    assert report["missing_calendar_dates_count"] == 1
    assert report["missing_calendar_dates_sample"] == ["2024-01-02"]
    assert report["bar_count"] == 2


def test_validation_flags_ohlcv_violations():
    bars = [
        th.HistoryBar("2024-01-01", 100, 90, 95, 100, 100),  # high below low
        th.HistoryBar("2024-01-02", 100, 110, 90, 95, 100),  # close outside range
        th.HistoryBar("2024-01-03", 100, 110, 90, 100, -5),  # negative volume
    ]
    report = th.validate_history_bars(bars, expected_start=date(2024, 1, 1), expected_end=date(2024, 1, 3))
    assert report["valid"] is False
    assert report["ohlcv_issue_count"] == 2
    assert report["volume_issue_count"] == 1


def test_validation_collapses_duplicates_and_counts_actions():
    bars = [
        th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100),
        th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100),
        th.HistoryBar("2024-01-02", 101, 103, 100, 102, 100),
    ]
    actions = [{"ex_date": "2024-01-02", "type": "dividend", "cash_amount": 2}]
    report = th.validate_history_bars(
        bars, expected_start=date(2024, 1, 1), expected_end=date(2024, 1, 2), actions=actions
    )
    assert report["duplicate_dates_removed"] == 1
    assert report["bar_count"] == 2
    assert report["corporate_actions_count"] == 1
    assert report["prices_adjusted"] is False
    assert any("corporate action" in warning for warning in report["warnings"])


def test_store_history_bars_writes_provenance(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/test")
    bars = [th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100)]
    result = th.store_history_bars(
        "RELIANCE", bars, source="tejhq", connect=_fake_connect(connection), retrieved_at=datetime(2026, 12, 17, tzinfo=timezone.utc)
    )
    assert result["storage"] == "postgres"
    assert result["stored"] == 1
    row = connection.executemany_rows[0]
    assert row[0] == "RELIANCE" and row[1] == "1d"
    assert row[8] == DataStatus.HISTORICAL.value
    assert row[9] == "tejhq"
    audit_sql, audit_params = connection.executed[-1]
    assert "market_ingestion_audit_events" in audit_sql
    assert audit_params[0] == "market_data_batch_stored" and audit_params[3] == "tejhq"


def test_store_history_bars_reports_unavailable_database():
    def broken(*args, **kwargs):
        raise RuntimeError("postgres_not_configured")

    result = th.store_history_bars("RELIANCE", [th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100)], source="tejhq", connect=broken)
    assert result["storage"] == "unavailable"
    assert result["stored"] == 0


def test_fetch_history_falls_back_to_bhavcopy(monkeypatch):
    def tejhq_unavailable(*args, **kwargs):
        raise th.TejHQError("upstream 503")

    monkeypatch.setattr(th, "fetch_tejhq_ohlcv", tejhq_unavailable)
    monkeypatch.setattr(
        th,
        "fetch_bhavcopy_history",
        lambda *args, **kwargs: [th.HistoryBar("2024-01-01", 100, 102, 99, 101, 100)],
    )
    monkeypatch.setattr(
        th,
        "fetch_corporate_actions",
        lambda *args, **kwargs: ([], None),
    )
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/test")
    result = th.fetch_history(["RELIANCE"], date(2024, 1, 1), date(2024, 1, 31), connect=_fake_connect(FakeConnection()))
    symbol = result["symbols"][0]
    assert symbol["fallback_used"] is True
    assert symbol["source"] == "nse_bhavcopy"
    assert symbol["coverage"]["bar_count"] == 1
    assert symbol["storage"]["storage"] == "postgres"


def test_fetch_history_reports_unavailable_without_fabrication(monkeypatch):
    def boom(*args, **kwargs):
        raise th.TejHQError("unreachable")

    monkeypatch.setattr(th, "fetch_tejhq_ohlcv", boom)
    monkeypatch.setattr(th, "fetch_bhavcopy_history", boom)
    monkeypatch.setattr(th, "fetch_corporate_actions", lambda *args, **kwargs: ([], None))
    result = th.fetch_history(["NOPE"], date(2024, 1, 1), date(2024, 1, 31), connect=_fake_connect)
    symbol = result["symbols"][0]
    assert symbol["coverage"]["bar_count"] == 0
    assert result["unavailable_symbols"] == ["NOPE"]
    assert symbol["storage"]["storage"] == "unavailable"


def test_market_batch_roundtrip_keeps_source_and_status():
    batch = MarketDataBatch(
        symbol="RELIANCE",
        interval="1d",
        status=DataStatus.HISTORICAL,
        source="tejhq",
        retrieved_at=datetime(2026, 12, 17, tzinfo=timezone.utc),
        bars=[{"timestamp": datetime(2024, 1, 1, tzinfo=timezone.utc), "open": 100, "high": 102, "low": 99, "close": 101, "volume": 100}],
    )
    assert batch.bars[0].close == 101
    assert batch.source == "tejhq"