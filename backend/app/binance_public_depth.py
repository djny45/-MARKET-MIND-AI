"""Read-only Binance Spot partial-depth feed for market research.

Consumes public partial order-book depth streams only. No account credentials,
order APIs, wallet access, persistence, or execution capability.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import math
import time
from typing import Any

from .binance_public_feed import configured_symbols

SOURCE = "binance_spot_public_partialDepth"
STREAM_BASE = "wss://stream.binance.com:9443/stream"
DEFAULT_SYMBOLS = ("BTCUSDT", "ETHUSDT")
DEPTH_LEVELS = 20
FRESH_SECONDS = 15


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError(f"{field} must be numeric")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field} must be finite")
    return number


def _levels(raw: Any, side: str, limit: int) -> list[list[float]]:
    if not isinstance(raw, list):
        raise ValueError(f"Binance depth {side} must be a list")
    rows: list[list[float]] = []
    for index, item in enumerate(raw[:limit]):
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            raise ValueError(f"Binance depth {side} level {index} must be [price, quantity]")
        price = _finite(item[0], f"{side} price")
        quantity = _finite(item[1], f"{side} quantity")
        if price <= 0 or quantity < 0:
            raise ValueError(f"{side} price must be positive and quantity non-negative")
        if quantity == 0:
            continue
        rows.append([price, quantity])
    rows.sort(key=lambda row: row[0], reverse=(side == "bids"))
    return rows


def normalize_binance_partial_depth(
    message: Any,
    *,
    expected_symbol: str | None = None,
    levels: int = DEPTH_LEVELS,
) -> dict[str, Any]:
    """Validate one Binance partial-depth payload without inventing levels."""
    if not isinstance(message, dict):
        raise ValueError("Binance depth message must be an object")
    payload = message.get("data", message)
    if not isinstance(payload, dict):
        raise ValueError("Binance depth payload must be an object")
    symbol = payload.get("s") or expected_symbol
    if not isinstance(symbol, str) or symbol != symbol.upper():
        raise ValueError("Binance depth symbol must be uppercase")
    if expected_symbol is not None and symbol != expected_symbol:
        raise ValueError("Binance depth symbol did not match the configured stream")
    update_id = payload.get("lastUpdateId")
    if isinstance(update_id, bool) or not isinstance(update_id, int) or update_id < 0:
        raise ValueError("Binance depth lastUpdateId must be a non-negative integer")
    if not isinstance(levels, int) or isinstance(levels, bool) or not 1 <= levels <= 100:
        raise ValueError("levels must be between 1 and 100")
    bids = _levels(payload.get("bids"), "bids", levels)
    asks = _levels(payload.get("asks"), "asks", levels)
    if not bids or not asks:
        raise ValueError("Binance depth payload omitted bids or asks")
    if bids[0][0] >= asks[0][0]:
        raise ValueError("Binance depth payload has a crossed book")
    return {
        "symbol": symbol,
        "last_update_id": update_id,
        "bids": bids,
        "asks": asks,
        "source": SOURCE,
        "exchange": "Binance Spot",
        "market_data_only": True,
        "research_only": True,
        "broker_execution": False,
    }


class BinancePublicDepthFeed:
    """Reconnectable in-memory consumer of public partial-depth streams."""

    def __init__(self, symbols: tuple[str, ...] | None = None, *, levels: int = DEPTH_LEVELS) -> None:
        self.symbols = symbols or configured_symbols()
        self.levels = levels
        self._books: dict[str, dict[str, Any]] = {}
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._connected = False
        self._last_message_monotonic: float | None = None
        self._last_message_monotonic_by_symbol: dict[str, float] = {}
        self._last_message_at: str | None = None
        self._last_message_at_by_symbol: dict[str, str] = {}
        self._last_error_type: str | None = None
        self._reconnect_count = 0

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._run(), name="binance-public-depth-feed")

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

    def ingest_message(self, raw: str | bytes, *, symbol: str | None = None) -> dict[str, Any]:
        try:
            payload = json.loads(raw)
        except (TypeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("invalid Binance depth JSON message") from exc
        stream_symbol = symbol
        if isinstance(payload, dict) and isinstance(payload.get("stream"), str):
            stream_symbol = payload["stream"].split("@", 1)[0].upper()
        if stream_symbol is None and isinstance(payload, dict) and isinstance(payload.get("s"), str):
            stream_symbol = payload["s"]
        row = normalize_binance_partial_depth(payload, expected_symbol=stream_symbol, levels=self.levels)
        if row["symbol"] not in self.symbols:
            raise ValueError("received a symbol that is not configured for this feed")
        self._books[row["symbol"]] = row
        now_monotonic = time.monotonic()
        now_utc = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        self._last_message_monotonic = now_monotonic
        self._last_message_monotonic_by_symbol[row["symbol"]] = now_monotonic
        self._last_message_at = now_utc
        self._last_message_at_by_symbol[row["symbol"]] = now_utc
        self._last_error_type = None
        return row

    def snapshot(self, symbol: str, limit: int = DEPTH_LEVELS) -> dict[str, Any]:
        normalized = symbol.strip().upper()
        if normalized not in self.symbols:
            raise ValueError("symbol is not configured for this feed")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        book = self._books.get(normalized)
        age = None
        last_seen = self._last_message_monotonic_by_symbol.get(normalized)
        if last_seen is not None:
            age = max(0.0, time.monotonic() - last_seen)
        fresh = age is not None and age <= FRESH_SECONDS and self._connected
        status = "live" if fresh and book else ("stale" if book else "unavailable")
        return {
            "symbol": normalized,
            "status": status,
            "source": SOURCE,
            "exchange": "Binance Spot",
            "feed_connected": self._connected,
            "last_message_at": self._last_message_at_by_symbol.get(normalized),
            "age_seconds": round(age, 3) if age is not None else None,
            "freshness_threshold_seconds": FRESH_SECONDS,
            "last_update_id": book["last_update_id"] if book else None,
            "bids": book["bids"][:limit] if book else [],
            "asks": book["asks"][:limit] if book else [],
            "research_only": True,
            "market_data_only": True,
            "broker_execution": False,
            "warning": None if fresh and book else "No fresh exchange depth message is available; do not display this as a live order book.",
        }

    def status(self) -> dict[str, Any]:
        age = None
        if self._last_message_monotonic is not None:
            age = max(0.0, time.monotonic() - self._last_message_monotonic)
        return {
            "enabled": self._task is not None and not self._task.done(),
            "connected": self._connected,
            "symbols": list(self.symbols),
            "levels": self.levels,
            "source": SOURCE,
            "last_message_at": self._last_message_at,
            "age_seconds": round(age, 3) if age is not None else None,
            "reconnect_count": self._reconnect_count,
            "last_error_type": self._last_error_type,
            "research_only": True,
            "broker_execution": False,
        }

    async def _run(self) -> None:
        import websockets

        streams = "/".join(
            f"{symbol.lower()}@depth{self.levels}@100ms" for symbol in self.symbols
        )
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