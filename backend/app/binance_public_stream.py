"""Read-only public Binance Spot aggregate-trade ingestion.

This adapter consumes public market-data messages only. It does not use account
credentials, private streams, order endpoints, broker functionality or wallet
access. Live-data claims remain gated by the server's configured source
attestation; connected transport alone is not sufficient provenance.
"""
from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
import json
import math
import re
from typing import Any, Callable
from urllib.parse import quote

SOURCE_ID = "binance_spot_aggtrade"
WS_BASE = "wss://stream.binance.com:9443/stream?streams="
_SYMBOL_RE = re.compile(r"^[A-Z0-9]{5,20}$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _positive_number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{field} must be finite and positive")
    return number


def _nonnegative_int(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a non-negative integer")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a non-negative integer") from exc
    if number < 0 or str(number) != str(value):
        raise ValueError(f"{field} must be a non-negative integer")
    return number


def normalize_agg_trade(payload: dict[str, Any], *, received_at: str | None = None) -> dict[str, Any]:
    """Convert a Binance Spot aggTrade message into the internal trade contract.

    Binance's 'm' field means buyer-is-maker. If true, the seller was the
    taker/aggressor; otherwise the buyer was the taker/aggressor.
    """
    if not isinstance(payload, dict):
        raise ValueError("aggregate trade payload must be an object")
    if "data" in payload:
        payload = payload["data"]
    if not isinstance(payload, dict) or payload.get("e") != "aggTrade":
        raise ValueError("message is not a Binance aggregate-trade event")

    symbol = payload.get("s")
    if not isinstance(symbol, str) or not _SYMBOL_RE.fullmatch(symbol.upper()):
        raise ValueError("symbol is missing or invalid")
    maker_flag = payload.get("m")
    if not isinstance(maker_flag, bool):
        raise ValueError("buyer-is-maker flag must be boolean")

    trade_time_ms = _nonnegative_int(payload.get("T"), "trade time")
    event_time_ms = _nonnegative_int(payload.get("E"), "event time")
    trade_id = _nonnegative_int(payload.get("a"), "aggregate trade id")
    first_id = _nonnegative_int(payload.get("f"), "first trade id")
    last_id = _nonnegative_int(payload.get("l"), "last trade id")
    if last_id < first_id:
        raise ValueError("last trade id cannot be less than first trade id")

    trade_time = datetime.fromtimestamp(trade_time_ms / 1000, tz=timezone.utc)
    event_time = datetime.fromtimestamp(event_time_ms / 1000, tz=timezone.utc)
    iso = lambda value: value.isoformat().replace("+00:00", "Z")
    return {
        "symbol": symbol.upper(),
        "price": _positive_number(payload.get("p"), "price"),
        "quantity": _positive_number(payload.get("q"), "quantity"),
        "timestamp": iso(trade_time),
        "event_timestamp": iso(event_time),
        "received_at": received_at or _utc_now(),
        "aggressor_side": "sell" if maker_flag else "buy",
        "buyer_is_market_maker": maker_flag,
        "aggregate_trade_id": trade_id,
        "first_trade_id": first_id,
        "last_trade_id": last_id,
        "source": SOURCE_ID,
        "venue": "BINANCE_SPOT",
        "transport": "public_websocket",
    }


class BinanceSpotPublicFeed:
    """Bounded, reconnecting consumer for public Spot aggregate trades."""

    def __init__(
        self,
        symbols: list[str] | tuple[str, ...] = ("BTCUSDT",),
        *,
        max_buffer: int = 5000,
        connect: Callable[..., Any] | None = None,
    ) -> None:
        normalized = []
        for raw in symbols:
            symbol = raw.strip().upper() if isinstance(raw, str) else ""
            if not _SYMBOL_RE.fullmatch(symbol):
                raise ValueError(f"invalid Binance Spot symbol: {raw!r}")
            if symbol not in normalized:
                normalized.append(symbol)
        if not normalized:
            raise ValueError("at least one Binance Spot symbol is required")
        if isinstance(max_buffer, bool) or not isinstance(max_buffer, int) or not 1 <= max_buffer <= 50000:
            raise ValueError("max_buffer must be between 1 and 50000")
        self.symbols = tuple(normalized)
        self._trades: deque[dict[str, Any]] = deque(maxlen=max_buffer)
        self._connect = connect
        self._task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()
        self._status: dict[str, Any] = {
            "enabled": True,
            "state": "stopped",
            "connected": False,
            "symbols": list(self.symbols),
            "source": SOURCE_ID,
            "venue": "BINANCE_SPOT",
            "last_event_at": None,
            "last_error_type": None,
            "buffered_trades": 0,
            "sequence_integrity": "not_established",
            "sequence_gap_count": 0,
            "duplicate_count": 0,
            "last_aggregate_trade_id": {},
            "note": "Public market-data only. No account or order access.",
        }

    @property
    def websocket_url(self) -> str:
        streams = "/".join(f"{quote(symbol.lower(), safe='')}@aggTrade" for symbol in self.symbols)
        return WS_BASE + quote(streams, safe="/@")

    def status(self, *, source_attested: bool = False) -> dict[str, Any]:
        return {
            **self._status,
            "buffered_trades": len(self._trades),
            "data_status": (
                "live"
                if self._status["connected"]
                and source_attested
                and self._status["sequence_integrity"] == "continuous_since_first_event"
                and self._status["last_event_at"] is not None
                else "unattested"
            ),
            "live_claim_allowed": bool(
                self._status["connected"]
                and source_attested
                and self._status["sequence_integrity"] == "continuous_since_first_event"
                and self._status["last_event_at"] is not None
            ),
            "research_only": True,
            "broker_execution": False,
        }

    def recent_trades(self, symbol: str, limit: int = 1000) -> list[dict[str, Any]]:
        normalized = symbol.strip().upper()
        if normalized not in self.symbols:
            raise ValueError("symbol is not enabled on this public feed")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5000:
            raise ValueError("limit must be between 1 and 5000")
        selected = [item.copy() for item in self._trades if item["symbol"] == normalized]
        return selected[-limit:]

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run(), name="binance-spot-public-aggtrade")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._status.update({"state": "stopped", "connected": False})

    async def _run(self) -> None:
        if self._connect is None:
            try:
                from websockets.asyncio.client import connect
            except ImportError as exc:
                self._status.update({"state": "unavailable", "connected": False,
                                     "last_error_type": type(exc).__name__})
                return
            connect = self._connect = connect

        backoff = 1
        while not self._stop_event.is_set():
            self._status.update({"state": "connecting", "connected": False})
            try:
                async with self._connect(
                    self.websocket_url, ping_interval=20, ping_timeout=20,
                    close_timeout=5, max_size=65536,
                ) as socket:
                    self._status.update({"state": "connected", "connected": True,
                                         "last_error_type": None})
                    backoff = 1
                    async for raw in socket:
                        if self._stop_event.is_set():
                            break
                        payload = json.loads(raw)
                        trade = normalize_agg_trade(payload)
                        if trade["symbol"] in self.symbols:
                            previous_id = self._status["last_aggregate_trade_id"].get(trade["symbol"])
                            current_id = trade["aggregate_trade_id"]
                            if previous_id is not None and current_id <= previous_id:
                                self._status["duplicate_count"] += 1
                                continue
                            if previous_id is not None and current_id != previous_id + 1:
                                self._status["sequence_gap_count"] += 1
                                self._status["sequence_integrity"] = "gap_detected"
                            elif previous_id is None and self._status["sequence_integrity"] == "not_established":
                                self._status["sequence_integrity"] = "continuous_since_first_event"
                            self._status["last_aggregate_trade_id"][trade["symbol"]] = current_id
                            self._trades.append(trade)
                            self._status["last_event_at"] = trade["received_at"]
                    if not self._stop_event.is_set():
                        raise ConnectionError("Binance public stream closed")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._status.update({
                    "state": "reconnecting",
                    "connected": False,
                    "last_error_type": type(exc).__name__,
                })
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2, 30)
        self._status.update({"state": "stopped", "connected": False})
