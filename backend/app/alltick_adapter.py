"""Evaluated read-only AllTick market-data adapter (REST + WebSocket state machine).

Issue #147 evaluation summary
-----------------------------
- Official repository: AllTick-Official/alltick-realtime-forex-crypto-stock-tick-finance-websocket-api
- Free tier limits: 1,000 HTTP req/day, 10 req/min combined, >=10s HTTP interval,
  1 WebSocket connection, max 5 subscribed codes per subscription type, 10s WS heartbeat.
- Licensing boundary: AllTick free tier is documented for development testing, and
  public website display/redistribution requires written display-use permission.
- Operational gate: This adapter is NOT registered in active ADAPTERS by default.
  Both DataLicensingGate authorization AND a server-side ALLTICK_API_TOKEN
  (passed via X-API-Key, never exposed to browsers or logs) are required before
  live/delayed quotes may be fetched. Without both, every call fails closed to
  UNAVAILABLE with an explicit reason and zero synthetic fallback.
- Research-only: strictly read-only market quotes (broker_execution=False,
  real_money=False). No order, account, or execution APIs exist here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import os
from typing import Any, Callable, Iterable
import urllib.error
import urllib.parse
import urllib.request

from .data_licensing_gate import DataLicensingGate
from .http_guard import open_no_redirect
from .market_data import DataStatus
from .market_quotes import MarketQuote, unavailable_quote

PROVIDER_NAME = "alltick-websocket"
REST_PROVIDER_NAME = "alltick-rest"

WS_GENERAL_ENDPOINT = "wss://quote.alltick.co/quote-b-ws-api"
WS_STOCK_ENDPOINT = "wss://quote.alltick.co/quote-stock-b-ws-api"
REST_GENERAL_ENDPOINT = "https://quote.alltick.co/quote-b-api/trade-tick"
REST_STOCK_ENDPOINT = "https://quote.alltick.co/quote-stock-b-api/trade-tick"

CMD_HEARTBEAT = 22000
CMD_SUBSCRIBE_TRADE = 22004
CMD_PUSH_TRADE = 22998

FREE_TIER_DAILY_LIMIT = 1000
FREE_TIER_RPM = 10
MIN_HTTP_INTERVAL_SECONDS = 10.0
MAX_WS_CONNECTIONS = 1
MAX_WS_CODES_PER_TYPE = 5
WS_HEARTBEAT_INTERVAL_SECONDS = 10.0
MAX_RESPONSE_BYTES = 256 * 1024
MAX_STALE_SECONDS = 300
MAX_FUTURE_SKEW_SECONDS = 30
RATE_LIMIT_STATUS_CODES = frozenset({429, 605, 606})


@dataclass(frozen=True)
class AllTickInstrumentSpec:
    code: str
    symbol: str
    name: str
    market_group: str
    asset_class: str
    currency: str
    price_unit: str
    venue: str
    endpoint_family: str  # "general" | "stock"


#: Verified official AllTick instrument mappings. Symbols not present here
#: remain UNAVAILABLE; broad index and CFD codes are never guessed.
ALLTICK_OFFICIAL_SYMBOLS: dict[str, AllTickInstrumentSpec] = {
    "BTCUSDT": AllTickInstrumentSpec(
        code="BTCUSDT", symbol="BTCUSDT", name="Bitcoin / Tether",
        market_group="crypto", asset_class="crypto", currency="USDT",
        price_unit="USDT per BTC", venue="AllTick Crypto", endpoint_family="general",
    ),
    "ETHUSDT": AllTickInstrumentSpec(
        code="ETHUSDT", symbol="ETHUSDT", name="Ethereum / Tether",
        market_group="crypto", asset_class="crypto", currency="USDT",
        price_unit="USDT per ETH", venue="AllTick Crypto", endpoint_family="general",
    ),
    "EURUSD": AllTickInstrumentSpec(
        code="EURUSD", symbol="EURUSD", name="Euro / US Dollar",
        market_group="forex", asset_class="forex", currency="USD",
        price_unit="USD per EUR", venue="AllTick FX", endpoint_family="general",
    ),
    "USDJPY": AllTickInstrumentSpec(
        code="USDJPY", symbol="USDJPY", name="US Dollar / Japanese Yen",
        market_group="forex", asset_class="forex", currency="JPY",
        price_unit="JPY per USD", venue="AllTick FX", endpoint_family="general",
    ),
    "GOLD": AllTickInstrumentSpec(
        code="GOLD", symbol="GOLD", name="Gold (AllTick Reference)",
        market_group="commodities", asset_class="commodity", currency="USD",
        price_unit="USD per troy ounce", venue="AllTick Commodities", endpoint_family="general",
    ),
    "SILVER": AllTickInstrumentSpec(
        code="SILVER", symbol="SILVER", name="Silver (AllTick Reference)",
        market_group="commodities", asset_class="commodity", currency="USD",
        price_unit="USD per troy ounce", venue="AllTick Commodities", endpoint_family="general",
    ),
    "USOIL": AllTickInstrumentSpec(
        code="USOIL", symbol="USOIL", name="US Crude Oil (AllTick Reference)",
        market_group="commodities", asset_class="commodity", currency="USD",
        price_unit="USD per barrel", venue="AllTick Commodities", endpoint_family="general",
    ),
    "AAPL.US": AllTickInstrumentSpec(
        code="AAPL.US", symbol="AAPL", name="Apple Inc.",
        market_group="us", asset_class="equity", currency="USD",
        price_unit="USD per share", venue="NASDAQ", endpoint_family="stock",
    ),
    "MSFT.US": AllTickInstrumentSpec(
        code="MSFT.US", symbol="MSFT", name="Microsoft Corp.",
        market_group="us", asset_class="equity", currency="USD",
        price_unit="USD per share", venue="NASDAQ", endpoint_family="stock",
    ),
}


def register_alltick_policy() -> None:
    """Register conservative free-tier pacing in the shared provider policy."""
    from .provider_policy import POLICIES, ProviderPolicy
    POLICIES.setdefault(
        REST_PROVIDER_NAME,
        ProviderPolicy(
            name=REST_PROVIDER_NAME,
            min_interval_seconds=MIN_HTTP_INTERVAL_SECONDS,
            burst=1,
            cache_ttl_seconds=15.0,
            max_backoff_seconds=60.0,
            max_retries=1,
        ),
    )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_tick_timestamp(tick_time_ms: Any, retrieved_at: datetime) -> tuple[datetime | None, str | None]:
    if isinstance(tick_time_ms, bool):
        return None, "AllTick tick_time must be a positive millisecond integer"
    if isinstance(tick_time_ms, str):
        if not tick_time_ms.isdigit():
            return None, "AllTick tick_time must be a positive millisecond integer"
        tick_time_ms = int(tick_time_ms)
    if not isinstance(tick_time_ms, int) or tick_time_ms <= 0:
        return None, "AllTick tick_time must be a positive millisecond integer"
    try:
        event_at = datetime.fromtimestamp(tick_time_ms / 1000.0, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None, "AllTick tick_time is outside supported timestamp range"
    if event_at > retrieved_at + timedelta(seconds=MAX_FUTURE_SKEW_SECONDS):
        return None, "AllTick tick timestamp is too far in the future"
    if retrieved_at - event_at > timedelta(seconds=MAX_STALE_SECONDS):
        return None, "AllTick tick is stale"
    return event_at, None


def _parse_price(raw_price: Any) -> float | None:
    if isinstance(raw_price, bool) or not isinstance(raw_price, (int, float, str)):
        return None
    try:
        price = float(raw_price)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(price) or price <= 0:
        return None
    return price


def _normalize_quote(
    spec: AllTickInstrumentSpec,
    *,
    price: float,
    event_at: datetime,
    retrieved_at: datetime,
    source: str,
    attested_sources: Iterable[str],
    licensed: bool,
) -> MarketQuote:
    attested = {s.strip().lower() for s in attested_sources if isinstance(s, str)}
    is_live_authorized = licensed and (source.lower() in attested or PROVIDER_NAME in attested)
    status = DataStatus.LIVE if is_live_authorized else DataStatus.HISTORICAL
    return MarketQuote(
        symbol=spec.symbol,
        name=spec.name,
        asset_class=spec.asset_class,
        market_group=spec.market_group,
        exchange=spec.venue,
        currency=spec.currency,
        price_unit=spec.price_unit,
        last=price,
        timestamp=event_at,
        retrieved_at=retrieved_at,
        status=status,
        source=source,
        instrument_id=f"{spec.market_group}:{spec.symbol}",
        attested_sources=frozenset(attested) if licensed else frozenset(),
    )


def _unavailable_for(
    code: str,
    reason: str,
    *,
    source: str,
    retrieved_at: datetime,
    spec: AllTickInstrumentSpec | None = None,
) -> MarketQuote:
    if spec is not None:
        return unavailable_quote(
            symbol=spec.symbol,
            name=spec.name,
            asset_class=spec.asset_class,
            market_group=spec.market_group,
            exchange=spec.venue,
            currency=spec.currency,
            source=source,
            reason=reason,
            timestamp=retrieved_at,
            instrument_id=f"{spec.market_group}:{spec.symbol}",
        )
    return unavailable_quote(
        symbol=code or "UNKNOWN",
        name=f"Unmapped AllTick symbol ({code or 'UNKNOWN'})",
        asset_class="unknown",
        market_group=None,
        exchange="AllTick",
        currency="USD",
        source=source,
        reason=reason,
        timestamp=retrieved_at,
    )


class AllTickRestAdapter:
    """Read-only AllTick REST adapter gated by DataLicensingGate and API token."""

    def __init__(
        self,
        *,
        licensing_gate: DataLicensingGate | None = None,
        token_env_var: str = "ALLTICK_API_TOKEN",
        fetcher: Callable[[str, dict[str, str], float], tuple[int, bytes]] | None = None,
        limiter: Any = None,
        timeout_seconds: float = 8.0,
    ) -> None:
        register_alltick_policy()
        from .provider_policy import LIMITER
        self._gate = licensing_gate or DataLicensingGate()
        self._token_env_var = token_env_var
        self._fetcher = fetcher or self._default_fetch
        self._limiter = limiter or LIMITER
        self._timeout_seconds = timeout_seconds

    def _default_fetch(self, url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with open_no_redirect(request, timeout=timeout) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise ValueError("AllTick response exceeded max allowed bytes")
                return int(getattr(response, "status", 200)), body
        except urllib.error.HTTPError as exc:
            return int(exc.code), b""

    def fetch_quote(
        self,
        code: str,
        *,
        attested_sources: Iterable[str] = (),
        now: datetime | None = None,
    ) -> MarketQuote:
        retrieved_at = now or _utc_now()
        clean_code = code.strip() if isinstance(code, str) else ""
        spec = ALLTICK_OFFICIAL_SYMBOLS.get(clean_code)
        if spec is None:
            return _unavailable_for(
                clean_code,
                f"Symbol {clean_code!r} is not in AllTick's verified official symbol list",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
            )

        policy = self._gate.validate(PROVIDER_NAME)
        if not policy.get("authorized"):
            return _unavailable_for(
                clean_code,
                f"AllTick blocked by licensing gate ({policy.get('status', 'pending_license_review')}): {policy.get('reason', 'licence review required')}",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )

        token = os.getenv(self._token_env_var, "").strip()
        if not token:
            return _unavailable_for(
                clean_code,
                f"Server-side {self._token_env_var} is not configured",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )

        base_url = REST_STOCK_ENDPOINT if spec.endpoint_family == "stock" else REST_GENERAL_ENDPOINT
        query_payload = json.dumps({"data": {"symbol_list": [{"code": spec.code}]}}, separators=(",", ":"))
        url = f"{base_url}?query={urllib.parse.quote(query_payload, safe='')}"
        headers = {
            "Accept": "application/json",
            "X-API-Key": token,
        }

        try:
            status_code, body = self._limiter.call(
                REST_PROVIDER_NAME,
                (REST_PROVIDER_NAME, "tick", spec.code),
                lambda: self._fetcher(url, headers, self._timeout_seconds),
            )
        except Exception as exc:
            return _unavailable_for(
                clean_code,
                f"AllTick REST transport failed: {type(exc).__name__}",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )

        if status_code in (401, 403):
            return _unavailable_for(
                clean_code,
                f"AllTick authentication failed (HTTP {status_code})",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )
        if status_code in RATE_LIMIT_STATUS_CODES:
            return _unavailable_for(
                clean_code,
                f"AllTick rate limit exceeded (status {status_code})",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )
        if status_code != 200:
            return _unavailable_for(
                clean_code,
                f"AllTick REST returned HTTP {status_code}",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )

        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _unavailable_for(
                clean_code,
                "AllTick REST returned malformed JSON",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )

        ret_code = payload.get("ret") if isinstance(payload, dict) else None
        if isinstance(ret_code, int) and ret_code in RATE_LIMIT_STATUS_CODES:
            return _unavailable_for(
                clean_code,
                f"AllTick API rate limit exceeded (ret={ret_code})",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )
        if isinstance(ret_code, int) and ret_code not in (200, 0):
            return _unavailable_for(
                clean_code,
                f"AllTick API rejected request (ret={ret_code})",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )

        tick_list = payload.get("data", {}).get("tick_list") if isinstance(payload, dict) else None
        if not isinstance(tick_list, list) or not tick_list:
            return _unavailable_for(
                clean_code,
                "AllTick REST response omitted tick_list",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )

        matching = next(
            (item for item in tick_list if isinstance(item, dict) and item.get("code") == spec.code),
            None,
        )
        if matching is None:
            return _unavailable_for(
                clean_code,
                f"AllTick REST response did not include requested code {spec.code}",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )

        price = _parse_price(matching.get("price"))
        if price is None:
            return _unavailable_for(
                clean_code,
                "AllTick tick price is non-finite, missing, or non-positive",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )

        event_at, ts_err = _parse_tick_timestamp(matching.get("tick_time"), retrieved_at)
        if ts_err is not None or event_at is None:
            return _unavailable_for(
                clean_code,
                ts_err or "Invalid AllTick tick_time",
                source=REST_PROVIDER_NAME,
                retrieved_at=retrieved_at,
                spec=spec,
            )

        return _normalize_quote(
            spec,
            price=price,
            event_at=event_at,
            retrieved_at=retrieved_at,
            source=REST_PROVIDER_NAME,
            attested_sources=attested_sources,
            licensed=True,
        )


class AllTickWebSocketStateMachine:
    """Transport-agnostic AllTick WebSocket protocol state machine."""

    def __init__(
        self,
        codes: Iterable[str],
        *,
        licensing_gate: DataLicensingGate | None = None,
        attested_sources: Iterable[str] = (),
        max_reconnect_backoff_seconds: float = 60.0,
    ) -> None:
        self._gate = licensing_gate or DataLicensingGate()
        self._attested_sources = tuple(attested_sources)
        self._max_backoff = max_reconnect_backoff_seconds
        unique_codes = list(dict.fromkeys(c.strip() for c in codes if isinstance(c, str) and c.strip()))
        if not unique_codes:
            raise ValueError("At least one official AllTick code is required")
        if len(unique_codes) > MAX_WS_CODES_PER_TYPE:
            raise ValueError(f"AllTick free tier allows at most {MAX_WS_CODES_PER_TYPE} subscribed codes")
        unknown = [c for c in unique_codes if c not in ALLTICK_OFFICIAL_SYMBOLS]
        if unknown:
            raise ValueError(f"Unverified AllTick codes rejected: {', '.join(unknown)}")
        self.codes: tuple[str, ...] = tuple(unique_codes)
        self.state: str = "disconnected"
        self.reconnect_attempts: int = 0
        self.last_heartbeat_at: datetime | None = None
        self._last_tick_ms: dict[str, int] = {}
        self._seen_seq: dict[str, set[tuple[int, float]]] = {}
        self._seq_counter: int = 0

    def can_connect(self) -> tuple[bool, str]:
        policy = self._gate.validate(PROVIDER_NAME)
        if not policy.get("authorized"):
            return False, str(policy.get("reason") or "AllTick pending licence review")
        if not os.getenv("ALLTICK_API_TOKEN", "").strip():
            return False, "ALLTICK_API_TOKEN is not configured"
        return True, "authorized"

    def build_subscribe_frame(self) -> dict[str, Any]:
        self._seq_counter += 1
        return {
            "cmd_id": CMD_SUBSCRIBE_TRADE,
            "seq_id": self._seq_counter,
            "trace": f"sub-{self._seq_counter}",
            "data": {"symbol_list": [{"code": code} for code in self.codes]},
        }

    def build_heartbeat_frame(self, now: datetime | None = None) -> dict[str, Any]:
        stamp = now or _utc_now()
        self.last_heartbeat_at = stamp
        self._seq_counter += 1
        return {
            "cmd_id": CMD_HEARTBEAT,
            "seq_id": self._seq_counter,
            "trace": f"hb-{self._seq_counter}",
            "data": {},
        }

    def heartbeat_due(self, now: datetime | None = None) -> bool:
        if self.state != "connected":
            return False
        if self.last_heartbeat_at is None:
            return True
        stamp = now or _utc_now()
        return (stamp - self.last_heartbeat_at).total_seconds() >= WS_HEARTBEAT_INTERVAL_SECONDS

    def on_connect(self, now: datetime | None = None) -> dict[str, Any]:
        ok, reason = self.can_connect()
        if not ok:
            self.state = "blocked"
            raise PermissionError(reason)
        self.state = "connected"
        self.reconnect_attempts = 0
        self.last_heartbeat_at = now or _utc_now()
        return self.build_subscribe_frame()

    def on_disconnect(self) -> dict[str, Any]:
        if self.state == "closed":
            return {"reconnect": False, "backoff_seconds": 0.0, "resubscribe": None}
        self.state = "reconnecting"
        self.reconnect_attempts += 1
        backoff = min(self._max_backoff, float(2 ** min(self.reconnect_attempts - 1, 6)))
        return {
            "reconnect": True,
            "attempt": self.reconnect_attempts,
            "backoff_seconds": backoff,
            "resubscribe": self.build_subscribe_frame(),
        }

    def close(self) -> None:
        self.state = "closed"

    def ingest_message(self, message: dict[str, Any], *, now: datetime | None = None) -> MarketQuote:
        retrieved_at = now or _utc_now()
        if not isinstance(message, dict):
            return _unavailable_for("UNKNOWN", "AllTick WS message must be a JSON object", source=PROVIDER_NAME, retrieved_at=retrieved_at)
        cmd_id = message.get("cmd_id")
        if cmd_id != CMD_PUSH_TRADE:
            return _unavailable_for("UNKNOWN", f"Unsupported AllTick WS cmd_id {cmd_id!r}", source=PROVIDER_NAME, retrieved_at=retrieved_at)
        data = message.get("data")
        if not isinstance(data, dict):
            return _unavailable_for("UNKNOWN", "AllTick WS tick omitted data object", source=PROVIDER_NAME, retrieved_at=retrieved_at)
        code = str(data.get("code") or "").strip()
        spec = ALLTICK_OFFICIAL_SYMBOLS.get(code)
        if spec is None or code not in self.codes:
            return _unavailable_for(code, f"Unsubscribed or unknown AllTick WS code {code!r}", source=PROVIDER_NAME, retrieved_at=retrieved_at, spec=spec)

        price = _parse_price(data.get("price"))
        if price is None:
            return _unavailable_for(code, "AllTick WS tick price is invalid", source=PROVIDER_NAME, retrieved_at=retrieved_at, spec=spec)

        raw_ms = data.get("tick_time")
        event_at, ts_err = _parse_tick_timestamp(raw_ms, retrieved_at)
        if ts_err is not None or event_at is None:
            return _unavailable_for(code, ts_err or "Invalid tick_time", source=PROVIDER_NAME, retrieved_at=retrieved_at, spec=spec)

        tick_ms = int(raw_ms)
        prev_ms = self._last_tick_ms.get(code)
        seen = self._seen_seq.setdefault(code, set())
        if (tick_ms, price) in seen:
            return _unavailable_for(code, "Duplicate AllTick WS tick rejected", source=PROVIDER_NAME, retrieved_at=retrieved_at, spec=spec)
        if prev_ms is not None and tick_ms < prev_ms:
            return _unavailable_for(code, "Out-of-order AllTick WS tick rejected", source=PROVIDER_NAME, retrieved_at=retrieved_at, spec=spec)

        self._last_tick_ms[code] = tick_ms
        seen.add((tick_ms, price))
        policy = self._gate.validate(PROVIDER_NAME)
        return _normalize_quote(
            spec,
            price=price,
            event_at=event_at,
            retrieved_at=retrieved_at,
            source=PROVIDER_NAME,
            attested_sources=self._attested_sources,
            licensed=bool(policy.get("authorized")),
        )


def alltick_evaluation_status() -> dict[str, Any]:
    """Secret-free evaluation manifest entry for /api/terminal/providers."""
    policy = DataLicensingGate().validate(PROVIDER_NAME)
    return {
        "name": PROVIDER_NAME,
        "rest_name": REST_PROVIDER_NAME,
        "active": False,
        "status": "pending_license_review" if not policy.get("authorized") else "ready_when_enabled",
        "authorized": bool(policy.get("authorized")),
        "reason": policy.get("reason"),
        "credential_env_var": "ALLTICK_API_TOKEN",
        "credential_configured": bool(os.getenv("ALLTICK_API_TOKEN", "").strip()),
        "supported_official_symbols": sorted(ALLTICK_OFFICIAL_SYMBOLS.keys()),
        "plan_limits": {
            "daily_http_requests": FREE_TIER_DAILY_LIMIT,
            "requests_per_minute": FREE_TIER_RPM,
            "min_http_interval_seconds": MIN_HTTP_INTERVAL_SECONDS,
            "max_ws_connections": MAX_WS_CONNECTIONS,
            "max_ws_codes_per_type": MAX_WS_CODES_PER_TYPE,
            "ws_heartbeat_interval_seconds": WS_HEARTBEAT_INTERVAL_SECONDS,
        },
        "research_only": True,
        "broker_execution": False,
    }
