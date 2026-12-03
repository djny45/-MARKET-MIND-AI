"""Read-only Binance Spot aggregate-trade feed for market research.

This adapter consumes only public market-data streams. It has no account
credentials, order APIs, wallet access, persistence, or execution capability.
"""
from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
import json
import os
import re
import time
from typing import Any

from .binance_public_market_data import normalize_binance_spot_agg_trade

SOURCE = "binance_spot_public_aggTrade"
STREAM_BASE = "wss://stream.binance.com:9443/stream"
DEFAULT_SYMBOLS = ("BTCUSDT", "ETHUSDT")
MAX_BUFFER_PER_SYMBOL = 2000
FRESH_SECONDS = 15


def configured_symbols(value: str | None = None) -> tuple[str, ...]:
    raw = value if value is not None else os.getenv("BINANCE_PUBLIC_FEED_SYMBOLS", ",".join(DEFAULT_SYMBOLS))
    symbols = tuple(dict.fromkeys(part.strip().upper() for part in raw.split(",") if part.strip()))
    if not symbols or len(symbols) > 20:
        raise ValueError("configure between 1 and 20 Binance Spot symbols")
    if any(not re.fullmatch(r"[A-Z0-9]{5,20}", symbol) for symbol in symbols):
        raise ValueError("feed symbols must be uppercase Binance symbols")
    return symbols


class BinancePublicTradeFeed:
    """Reconnectable in-memory consumer of Binance public aggregate trades."""

    def __init__(self, symbols: tuple[str, ...] | None = None) -> None:
        self.symbols = symbols or configured_symbols()
        self._trades = {symbol: deque(maxlen=MAX_BUFFER_PER_SYMBOL) for symbol in self.symbols}
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._connected = False
        self._last_message_monotonic: float | None = None
        self._last_message_monotonic_by_symbol: dict[str, float] = {}
        self._last_message_at: str | None = None
        self._last_message_at_by_symbol: dict[str, str] = {}
        self._last_error_type: str | None = None
        self._reconnect_count = 0

    @property
    def enabled(self) -> bool:
        return True

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._run(), name="binance-public-trade-feed")

    async def stop(self) -> None:
        self._stop.set()
        task = self._task
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._task = None
        self._connected = False

    def ingest_message(self, raw: str | bytes) -> dict[str, Any]:
        """Parse one combined-stream or raw aggTrade message without network I/O."""
        try:
            payload = json.loads(raw)
        except (TypeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("invalid Binance WebSocket JSON message") from exc
        if not isinstance(payload, dict):
            raise ValueError("Binance WebSocket message must be an object")
        event = payload.get("data", payload)
        if not isinstance(event, dict):
            raise ValueError("Binance aggTrade payload must be an object")
        row = normalize_binance_spot_agg_trade(event)
        symbol = row["symbol"]
        if symbol not in self._trades:
            raise ValueError("received a symbol that is not configured for this feed")
        # Keep provenance and timestamps from the exchange normalizer unchanged.
        self._trades[symbol].append(row)
        now_monotonic = time.monotonic()
        now_utc = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        self._last_message_monotonic = now_monotonic
        self._last_message_monotonic_by_symbol[symbol] = now_monotonic
        self._last_message_at = now_utc
        self._last_message_at_by_symbol[symbol] = now_utc
        self._last_error_type = None
        return row

    def snapshot(self, symbol: str, limit: int = 200) -> dict[str, Any]:
        normalized = symbol.strip().upper()
        if normalized not in self._trades:
            raise ValueError("symbol is not configured for this feed")
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        age = None
        symbol_last = self._last_message_monotonic_by_symbol.get(normalized)
        if symbol_last is not None:
            age = max(0.0, time.monotonic() - symbol_last)
        fresh = age is not None and age <= FRESH_SECONDS and self._connected
        rows = list(self._trades[normalized])[-limit:]
        return {
            "symbol": normalized,
            "status": "live" if fresh and rows else ("stale" if rows else "unavailable"),
            "source": SOURCE,
            "exchange": "Binance Spot",
            "feed_connected": self._connected,
            "last_message_at": self._last_message_at_by_symbol.get(normalized),
            "age_seconds": round(age, 3) if age is not None else None,
            "freshness_threshold_seconds": FRESH_SECONDS,
            "trade_count": len(rows),
            "trades": rows,
            "research_only": True,
            "market_data_only": True,
            "broker_execution": False,
            "warning": None if fresh and rows else "No fresh exchange trade message is available; do not display this as a live quote.",
        }

    def status(self) -> dict[str, Any]:
        age = None
        if self._last_message_monotonic is not None:
            age = max(0.0, time.monotonic() - self._last_message_monotonic)
        return {
            "enabled": self._task is not None and not self._task.done(),
            "connected": self._connected,
            "symbols": list(self.symbols),
            "source": SOURCE,
            "last_message_at": self._last_message_at,
            "age_seconds": round(age, 3) if age is not None else None,
            "reconnect_count": self._reconnect_count,
            "last_error_type": self._last_error_type,
            "research_only": True,
            "broker_execution": False,
        }

    async def _run(self) -> None:
        # websockets is installed explicitly in backend/requirements.txt.
        import websockets

        streams = "/".join(f"{symbol.lower()}@aggTrade" for symbol in self.symbols)
        url = f"{STREAM_BASE}?streams={streams}"
        delay = 1.0
        while not self._stop.is_set():
            try:
                async with websockets.connect(
                    url, ping_interval=20, ping_timeout=20, close_timeout=5,
                    open_timeout=10, max_queue=1000,
                ) as socket:
                    self._connected = True
                    delay = 1.0
                    async for raw in socket:
                        try:
                            self.ingest_message(raw)
                        except ValueError:
                            # A malformed or unexpected event is discarded, not
                            # converted into a synthetic observation.
                            continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._last_error_type = type(exc).__name__
                self._reconnect_count += 1
            finally:
                self._connected = False
            if not self._stop.is_set():
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    pass
                delay = min(delay * 2, 30.0)
