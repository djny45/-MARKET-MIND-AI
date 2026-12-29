"""Tests for Issue #138: raw-event order flow, 5-market health observability, and inactive n8n monitor."""
from __future__ import annotations

import importlib.util
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.five_market_health import build_five_market_health_report
from app.main import app
from app.orderflow_ingestion import (
    compute_tpo_profile,
    compute_volume_profile,
    validate_orderflow_stream,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MONITOR_PATH = REPO_ROOT / "docs" / "n8n" / "market-mind-data-health-monitor.json"
CHECKER_PATH = REPO_ROOT / ".agents" / "skills" / "n8n-workflow-check" / "scripts" / "check_workflow.py"


class ResearchOps138Tests(unittest.TestCase):
    def test_orderflow_stream_detects_all_integrity_anomalies_and_resync(self):
        events = [
            # Valid trade seq 1
            {
                "event_type": "trade", "venue": "binance", "provider": "binance_public",
                "instrument": "BTCUSDT", "source_event_id": "t1",
                "exchange_ts": "2026-12-29T10:00:00Z", "receive_ts": "2026-12-29T10:00:01Z",
                "sequence_number": 1, "raw_payload_ref": "raw://t1",
                "price": 48100.0, "size": 0.5, "aggressor_side": "buy",
            },
            # Duplicate ID
            {
                "event_type": "trade", "venue": "binance", "provider": "binance_public",
                "instrument": "BTCUSDT", "source_event_id": "t1",
                "exchange_ts": "2026-12-29T10:00:01Z", "receive_ts": "2026-12-29T10:00:02Z",
                "sequence_number": 2, "raw_payload_ref": "raw://t1dup",
                "price": 48101.0, "size": 0.2, "aggressor_side": "buy",
            },
            # Symbol mismatch
            {
                "event_type": "trade", "venue": "binance", "provider": "binance_public",
                "instrument": "ETHUSDT", "source_event_id": "t2",
                "exchange_ts": "2026-12-29T10:00:02Z", "receive_ts": "2026-12-29T10:00:03Z",
                "sequence_number": 2, "raw_payload_ref": "raw://t2",
                "price": 3200.0, "size": 1.0, "aggressor_side": "sell",
            },
            # Sequence gap (jumps from 1 -> 5) + stale feed (lag 45s)
            {
                "event_type": "trade", "venue": "binance", "provider": "binance_public",
                "instrument": "BTCUSDT", "source_event_id": "t3",
                "exchange_ts": "2026-12-29T10:00:05Z", "receive_ts": "2026-12-29T10:00:50Z",
                "sequence_number": 5, "raw_payload_ref": "raw://t3",
                "price": 48110.0, "size": 1.2, "aggressor_side": "sell",
            },
            # Out of order (seq 3 < 5)
            {
                "event_type": "trade", "venue": "binance", "provider": "binance_public",
                "instrument": "BTCUSDT", "source_event_id": "t4",
                "exchange_ts": "2026-12-29T10:00:06Z", "receive_ts": "2026-12-29T10:00:07Z",
                "sequence_number": 3, "raw_payload_ref": "raw://t4",
                "price": 48105.0, "size": 0.4, "aggressor_side": "buy",
            },
            # Future timestamp (exchange_ts 20s ahead of receive_ts)
            {
                "event_type": "trade", "venue": "binance", "provider": "binance_public",
                "instrument": "BTCUSDT", "source_event_id": "t5",
                "exchange_ts": "2026-12-29T10:01:20Z", "receive_ts": "2026-12-29T10:01:00Z",
                "sequence_number": 6, "raw_payload_ref": "raw://t5",
                "price": 48115.0, "size": 0.3, "aggressor_side": "buy",
            },
            # Malformed event
            {"event_type": "trade", "instrument": "BTCUSDT"},
            # Reconnect + snapshot resync at seq 100, then valid trade seq 101
            {"event_type": "reconnect"},
            {"event_type": "snapshot_resync", "sequence_number": 100},
            {
                "event_type": "trade", "venue": "binance", "provider": "binance_public",
                "instrument": "BTCUSDT", "source_event_id": "t6",
                "exchange_ts": "2026-12-29T10:02:00Z", "receive_ts": "2026-12-29T10:02:01Z",
                "sequence_number": 101, "raw_payload_ref": "raw://t6",
                "price": 48120.0, "size": 2.0, "aggressor_side": "buy",
            },
        ]
        res = validate_orderflow_stream(events, expected_instrument="BTCUSDT")
        self.assertEqual(res["accepted_count"], 3)
        self.assertEqual(res["reconnect_count"], 1)
        self.assertEqual(res["resync_count"], 1)
        self.assertEqual(res["footprint_status"], "AVAILABLE")
        # DOM heatmap stays UNAVAILABLE without sufficient depth updates
        self.assertEqual(res["dom_heatmap_status"], "UNAVAILABLE")
        kinds = {a["kind"] for a in res["anomalies"]}
        for expected in ("duplicate_event_id", "symbol_mismatch", "sequence_gap", "stale_feed", "out_of_order", "future_timestamp", "malformed_event"):
            self.assertIn(expected, kinds)

    def test_deterministic_volume_profile_and_tpo(self):
        trades = [
            {"price": 100.0, "size": 10.0},
            {"price": 101.0, "size": 50.0},
            {"price": 102.0, "size": 30.0},
            {"price": 103.0, "size": 10.0},
        ]
        vp = compute_volume_profile(trades, tick_size=1.0)
        self.assertEqual(vp["poc"], 101.0)
        self.assertEqual(vp["val"], 101.0)
        self.assertEqual(vp["vah"], 102.0)

        bars = [
            {"low": 100.0, "high": 102.0},
            {"low": 101.0, "high": 103.0},
            {"low": 101.0, "high": 102.0},
        ]
        tpo = compute_tpo_profile(bars, tick_size=1.0)
        self.assertIn(tpo["tpo_poc"], (101.0, 102.0))
        self.assertGreaterEqual(tpo["tpo_vah"], tpo["tpo_poc"])
        self.assertLessEqual(tpo["tpo_val"], tpo["tpo_poc"])

    def test_five_market_health_never_promotes_historical_or_synthetic_to_live(self):
        now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        report = build_five_market_health_report(
            observations=[
                {"instrument": "SPX", "status": "LIVE", "is_historical": True, "event_time": "2026-12-29T11:59:50Z", "receive_time": "2026-12-29T11:59:55Z"},
                {"instrument": "NIFTY50", "status": "LIVE", "demo_mode": True, "event_time": "2026-12-29T11:59:50Z"},
                {"instrument": "BTCUSDT", "status": "LIVE", "event_time": "2026-12-29T11:59:45Z", "receive_time": "2026-12-29T11:59:46Z"},
                {"instrument": "XAUUSD", "status": "DELAYED", "event_time": "2026-12-29T11:50:00Z"},
                {"instrument": "XAGUSD", "status": "HISTORICAL", "event_time": "2026-12-28T20:00:00Z"},
                {"instrument": "CL=F", "status": "DELAYED", "event_time": "2026-12-29T11:45:00Z"},
            ],
            now=now,
        )
        by_sym = {x["instrument"]: x for x in report["instruments"]}
        self.assertEqual(report["markets"], ["US", "India", "Forex", "Crypto", "Commodities"])
        self.assertEqual(by_sym["SPX"]["status"], "HISTORICAL")
        self.assertEqual(by_sym["NIFTY50"]["status"], "SYNTHETIC")
        self.assertEqual(by_sym["BTCUSDT"]["status"], "LIVE")
        self.assertEqual(by_sym["USDINR"]["status"], "UNAVAILABLE")
        self.assertIn("XAUUSD", by_sym)
        self.assertIn("XAGUSD", by_sym)
        self.assertIn("CL=F", by_sym)

    def test_n8n_monitor_is_inactive_and_structurally_valid(self):
        spec = importlib.util.spec_from_file_location("check_workflow", CHECKER_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        wf = json.loads(MONITOR_PATH.read_text(encoding="utf-8"))
        self.assertIs(wf["active"], False)
        self.assertEqual(mod.check(wf), [])

    def test_api_routes(self):
        client = TestClient(app)
        r = client.get("/api/research-ops/five-market-health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["markets"]), 5)


if __name__ == "__main__":
    unittest.main()
