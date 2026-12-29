"""Read-only Binance Spot and USD-M Futures market-data adapter (Issue #140).

Strictly research-only (broker_execution=False, real_money=False):
- Consumes ONLY public, unauthenticated Binance Spot and USD-M Futures REST
  endpoints. No API keys, no signed endpoints, no account/wallet/order routes.
- Explicitly distinguishes Spot, Perpetual Futures, and Dated Futures contracts
  via canonical instrument IDs (e.g. binance:spot:BTCUSDT,
  binance:usdm_perp:BTCUSDT, binance:usdm_dated:BTCUSDT_260925).
- Never blends Binance exchange data with CoinGecko aggregated observations.
- Every response includes provider, canonical_instrument_id, venue,
  contract_type, quote_currency, event_at, retrieved_at, status (bound to
  operator attestation and freshness rules), source_payload_fingerprint
  (SHA-256), and validation_diagnostics.
- Provider failures, invalid/crossed/stale payloads, and rate limits produce
  explicit UNAVAILABLE responses with reasons — never fabricated guesses.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import re
from typing import Any, Callable, Iterable
import urllib.error
import urllib.parse
import urllib.request

from .http_guard import open_no_redirect
from .market_data import DataStatus
from .provider_adapters import ProviderError

SPOT_PROVIDER_NAME = "binance-public-spot"
FUTURES_PROVIDER_NAME = "binance-public-usdm-futures"

SPOT_BASE_URL = "https://data-api.binance.vision"
FUTURES_BASE_URL = "https://fapi.binance.com"

MAX_RESPONSE_BYTES = 512 * 1024
MAX_STALE_SECONDS = 120
MAX_FUTURE_SKEW_SECONDS = 30
SYMBOL_RE = re.compile(r"^[A-Z0-9_]{5,24}$")
DATED_SUFFIX_RE = re.compile(r"_[0-9]{6}$")
VALID_INTERVALS = frozenset({"1m", "5m", "15m", "30m", "1h", "4h", "1d"})
VALID_HIST_PERIODS = frozenset({"5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d"})
KNOWN_QUOTE_ASSETS = ("USDT", "USDC", "FDUSD", "BUSD", "BTC", "ETH", "BNB")


def _register_binance_policies() -> None:
    from .provider_policy import POLICIES, ProviderPolicy

    POLICIES.setdefault(
        SPOT_PROVIDER_NAME,
        ProviderPolicy(
            name=SPOT_PROVIDER_NAME,
            min_interval_seconds=0.5,
            burst=2,
            cache_ttl_seconds=2.0,
            max_backoff_seconds=60.0,
            max_retries=2,
        ),
    )
    POLICIES.setdefault(
        FUTURES_PROVIDER_NAME,
        ProviderPolicy(
            name=FUTURES_PROVIDER_NAME,
            min_interval_seconds=0.5,
            burst=2,
            cache_ttl_seconds=2.0,
            max_backoff_seconds=60.0,
            max_retries=2,
        ),
    )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if dt else None


def _fingerprint(raw_bytes: bytes) -> str:
    return hashlib.sha256(raw_bytes).hexdigest()


def _infer_quote_currency(symbol: str) -> str:
    base = symbol.split("_", 1)[0]
    for quote in KNOWN_QUOTE_ASSETS:
        if base.endswith(quote) and len(base) > len(quote):
            return quote
    return "UNKNOWN"


def classify_binance_instrument(symbol: str, market_type: str) -> dict[str, str]:
    """Return canonical ID, venue, contract_type, and quote_currency without blending."""
    clean = symbol.strip().upper() if isinstance(symbol, str) else ""
    if not SYMBOL_RE.fullmatch(clean):
        raise ValueError(f"Invalid Binance symbol format: {symbol!r}")
    mtype = market_type.strip().lower()
    if mtype == "spot":
        if DATED_SUFFIX_RE.search(clean):
            raise ValueError(f"Dated futures symbol {clean!r} is not valid for Binance Spot")
        return {
            "symbol": clean,
            "market_type": "spot",
            "contract_type": "spot",
            "venue": "Binance Spot",
            "provider": SPOT_PROVIDER_NAME,
            "canonical_instrument_id": f"binance:spot:{clean}",
            "quote_currency": _infer_quote_currency(clean),
        }
    if mtype in ("futures", "usdm", "usdm_futures"):
        is_dated = bool(DATED_SUFFIX_RE.search(clean))
        contract_type = "dated_future" if is_dated else "perpetual"
        prefix = "usdm_dated" if is_dated else "usdm_perp"
        return {
            "symbol": clean,
            "market_type": "usdm_futures",
            "contract_type": contract_type,
            "venue": "Binance USD-M Futures",
            "provider": FUTURES_PROVIDER_NAME,
            "canonical_instrument_id": f"binance:{prefix}:{clean}",
            "quote_currency": _infer_quote_currency(clean),
        }
    raise ValueError(f"Unsupported Binance market_type: {market_type!r}")


def _finite_float(value: Any, *, allow_zero: bool = False, allow_negative: bool = False) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    if not allow_negative and num < 0:
        return None
    if not allow_zero and not allow_negative and num <= 0:
        return None
    return num


def _parse_epoch_ms(value: Any, retrieved_at: datetime, *, allow_historical: bool = False) -> tuple[datetime | None, str | None]:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None, "Event timestamp must be a positive Unix-millisecond integer"
    try:
        event_at = datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None, "Event timestamp is outside supported range"
    if event_at > retrieved_at + timedelta(seconds=MAX_FUTURE_SKEW_SECONDS):
        return None, "Event timestamp is in the future beyond allowed clock skew"
    if not allow_historical and (retrieved_at - event_at) > timedelta(seconds=MAX_STALE_SECONDS):
        return None, f"Observation is stale (older than {MAX_STALE_SECONDS}s)"
    return event_at, None


def _resolve_status(provider: str, *, attested_sources: Iterable[str], stale: bool = False) -> DataStatus:
    if stale:
        return DataStatus.UNAVAILABLE
    attested = {s.strip().lower() for s in attested_sources if isinstance(s, str)}
    return DataStatus.LIVE if provider.lower() in attested else DataStatus.HISTORICAL


def _envelope(
    meta: dict[str, str],
    *,
    data_type: str,
    status: DataStatus,
    event_at: datetime | None,
    retrieved_at: datetime,
    data: Any,
    fingerprint: str | None,
    diagnostics: list[str],
    reason: str | None = None,
) -> dict[str, Any]:
    return {
        "provider": meta["provider"],
        "canonical_instrument_id": meta["canonical_instrument_id"],
        "symbol": meta["symbol"],
        "venue": meta["venue"],
        "market_type": meta["market_type"],
        "contract_type": meta["contract_type"],
        "quote_currency": meta["quote_currency"],
        "data_type": data_type,
        "status": status.value,
        "event_at": _iso(event_at),
        "retrieved_at": _iso(retrieved_at),
        "source_payload_fingerprint": fingerprint,
        "validation_diagnostics": diagnostics,
        "reason": reason,
        "data": data if status != DataStatus.UNAVAILABLE else None,
        "research_only": True,
        "broker_execution": False,
        "real_money": False,
    }


def _unavailable_envelope(
    meta: dict[str, str],
    *,
    data_type: str,
    retrieved_at: datetime,
    reason: str,
    fingerprint: str | None = None,
    diagnostics: list[str] | None = None,
    event_at: datetime | None = None,
) -> dict[str, Any]:
    diags = list(diagnostics or [])
    if reason not in diags:
        diags.append(reason)
    return _envelope(
        meta,
        data_type=data_type,
        status=DataStatus.UNAVAILABLE,
        event_at=event_at,
        retrieved_at=retrieved_at,
        data=None,
        fingerprint=fingerprint,
        diagnostics=diags,
        reason=reason,
    )


class BinancePublicMarketAdapter:
    """Strictly read-only Binance Spot + USD-M Futures public REST adapter."""

    def __init__(
        self,
        *,
        fetcher: Callable[[str, dict[str, str], float], tuple[int, dict[str, str], bytes]] | None = None,
        limiter: Any = None,
        timeout_seconds: float = 8.0,
    ) -> None:
        _register_binance_policies()
        from .provider_policy import LIMITER

        self._fetcher = fetcher or self._default_fetch
        self._limiter = limiter or LIMITER
        self._timeout_seconds = timeout_seconds

    def _default_fetch(self, url: str, headers: dict[str, str], timeout: float) -> tuple[int, dict[str, str], bytes]:
        # Strictly public: never attach API keys or signed query parameters.
        if any(k.lower() in ("x-mbx-apikey", "authorization") for k in headers):
            raise ValueError("Binance public adapter refuses authenticated headers")
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with open_no_redirect(request, timeout=timeout) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise ProviderError("Binance response exceeded maximum allowed payload size")
                resp_headers = {k.lower(): v for k, v in response.headers.items()}
                return int(getattr(response, "status", 200)), resp_headers, body
        except urllib.error.HTTPError as exc:
            resp_headers = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
            return int(exc.code), resp_headers, b""

    def _get_json(self, provider: str, base_url: str, path: str, params: dict[str, Any] | None = None) -> tuple[Any | None, str | None, str | None]:
        query = urllib.parse.urlencode(params or {})
        url = f"{base_url}{path}" + (f"?{query}" if query else "")
        headers = {"Accept": "application/json", "User-Agent": "MarketMindAI-Research/1.0"}

        def _invoke() -> tuple[Any, str]:
            status, resp_headers, raw = self._fetcher(url, headers, self._timeout_seconds)
            if status == 429 or status >= 500:
                retry_after = resp_headers.get("retry-after")
                suffix = f" (Retry-After: {retry_after})" if retry_after else ""
                raise ProviderError(f"Binance public endpoint returned HTTP {status}{suffix}")
            if status != 200:
                raise ProviderError(f"Binance public endpoint returned HTTP {status}")
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ProviderError("Binance response exceeded maximum allowed payload size")
            fp = _fingerprint(raw)
            try:
                decoded = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ProviderError("Binance returned malformed JSON") from exc
            return decoded, fp

        try:
            decoded, fp = self._limiter.call(provider, (provider, path, query), _invoke)
            return decoded, fp, None
        except Exception as exc:
            return None, None, str(exc)

    # ------------------------------------------------------------------
    # Spot & Futures shared builders
    # ------------------------------------------------------------------

    def fetch_ticker(
        self,
        symbol: str,
        *,
        market_type: str = "spot",
        attested_sources: Iterable[str] = (),
        now: datetime | None = None,
    ) -> dict[str, Any]:
        retrieved_at = now or _utc_now()
        meta = classify_binance_instrument(symbol, market_type)
        base_url = SPOT_BASE_URL if meta["market_type"] == "spot" else FUTURES_BASE_URL
        path = "/api/v3/ticker/24hr" if meta["market_type"] == "spot" else "/fapi/v1/ticker/24hr"
        payload, fp, err = self._get_json(meta["provider"], base_url, path, {"symbol": meta["symbol"]})
        if err or not isinstance(payload, dict):
            return _unavailable_envelope(meta, data_type="ticker_24hr", retrieved_at=retrieved_at, reason=err or "Invalid ticker payload", fingerprint=fp)
        if payload.get("symbol") != meta["symbol"]:
            return _unavailable_envelope(meta, data_type="ticker_24hr", retrieved_at=retrieved_at, reason="Ticker symbol mismatch", fingerprint=fp)
        last = _finite_float(payload.get("lastPrice"))
        if last is None:
            return _unavailable_envelope(meta, data_type="ticker_24hr", retrieved_at=retrieved_at, reason="Ticker lastPrice is non-finite or non-positive", fingerprint=fp)
        event_at, ts_err = _parse_epoch_ms(payload.get("closeTime"), retrieved_at)
        if ts_err:
            return _unavailable_envelope(meta, data_type="ticker_24hr", retrieved_at=retrieved_at, reason=ts_err, fingerprint=fp)
        status = _resolve_status(meta["provider"], attested_sources=attested_sources)
        return _envelope(
            meta,
            data_type="ticker_24hr",
            status=status,
            event_at=event_at,
            retrieved_at=retrieved_at,
            fingerprint=fp,
            diagnostics=["validated:ticker_24hr"],
            data={
                "last_price": last,
                "price_change_pct": _finite_float(payload.get("priceChangePercent"), allow_zero=True, allow_negative=True),
                "high_price": _finite_float(payload.get("highPrice")),
                "low_price": _finite_float(payload.get("lowPrice")),
                "volume": _finite_float(payload.get("volume"), allow_zero=True),
                "quote_volume": _finite_float(payload.get("quoteVolume"), allow_zero=True),
            },
        )

    def fetch_book_ticker(
        self,
        symbol: str,
        *,
        market_type: str = "spot",
        attested_sources: Iterable[str] = (),
        now: datetime | None = None,
    ) -> dict[str, Any]:
        retrieved_at = now or _utc_now()
        meta = classify_binance_instrument(symbol, market_type)
        base_url = SPOT_BASE_URL if meta["market_type"] == "spot" else FUTURES_BASE_URL
        path = "/api/v3/ticker/bookTicker" if meta["market_type"] == "spot" else "/fapi/v1/ticker/bookTicker"
        payload, fp, err = self._get_json(meta["provider"], base_url, path, {"symbol": meta["symbol"]})
        if err or not isinstance(payload, dict):
            return _unavailable_envelope(meta, data_type="book_ticker", retrieved_at=retrieved_at, reason=err or "Invalid bookTicker payload", fingerprint=fp)
        if payload.get("symbol") != meta["symbol"]:
            return _unavailable_envelope(meta, data_type="book_ticker", retrieved_at=retrieved_at, reason="BookTicker symbol mismatch", fingerprint=fp)
        bid = _finite_float(payload.get("bidPrice"))
        ask = _finite_float(payload.get("askPrice"))
        bid_qty = _finite_float(payload.get("bidQty"), allow_zero=True)
        ask_qty = _finite_float(payload.get("askQty"), allow_zero=True)
        if bid is None or ask is None:
            return _unavailable_envelope(meta, data_type="book_ticker", retrieved_at=retrieved_at, reason="BookTicker bid/ask is missing or non-finite", fingerprint=fp)
        if ask < bid:
            return _unavailable_envelope(meta, data_type="book_ticker", retrieved_at=retrieved_at, reason="Crossed bid/ask rejected (askPrice < bidPrice)", fingerprint=fp)
        raw_time = payload.get("time")
        if raw_time is not None:
            event_at, ts_err = _parse_epoch_ms(raw_time, retrieved_at)
            if ts_err:
                return _unavailable_envelope(meta, data_type="book_ticker", retrieved_at=retrieved_at, reason=ts_err, fingerprint=fp)
        else:
            event_at = retrieved_at
        status = _resolve_status(meta["provider"], attested_sources=attested_sources)
        return _envelope(
            meta,
            data_type="book_ticker",
            status=status,
            event_at=event_at,
            retrieved_at=retrieved_at,
            fingerprint=fp,
            diagnostics=["validated:book_ticker", "non_crossed_bbo"],
            data={
                "bid_price": bid,
                "bid_qty": bid_qty,
                "ask_price": ask,
                "ask_qty": ask_qty,
                "spread": round(ask - bid, 10),
            },
        )

    def fetch_klines(
        self,
        symbol: str,
        *,
        market_type: str = "spot",
        interval: str = "1h",
        limit: int = 50,
        attested_sources: Iterable[str] = (),
        now: datetime | None = None,
    ) -> dict[str, Any]:
        retrieved_at = now or _utc_now()
        meta = classify_binance_instrument(symbol, market_type)
        if interval not in VALID_INTERVALS:
            return _unavailable_envelope(meta, data_type="klines", retrieved_at=retrieved_at, reason=f"Unsupported interval {interval!r}")
        if not 1 <= limit <= 500:
            return _unavailable_envelope(meta, data_type="klines", retrieved_at=retrieved_at, reason="limit must be between 1 and 500")
        base_url = SPOT_BASE_URL if meta["market_type"] == "spot" else FUTURES_BASE_URL
        path = "/api/v3/klines" if meta["market_type"] == "spot" else "/fapi/v1/klines"
        payload, fp, err = self._get_json(meta["provider"], base_url, path, {"symbol": meta["symbol"], "interval": interval, "limit": limit})
        if err or not isinstance(payload, list) or not payload:
            return _unavailable_envelope(meta, data_type="klines", retrieved_at=retrieved_at, reason=err or "Empty or invalid klines payload", fingerprint=fp)

        bars: list[dict[str, Any]] = []
        last_open_ms: int | None = None
        for row in payload:
            if not isinstance(row, list) or len(row) < 7:
                return _unavailable_envelope(meta, data_type="klines", retrieved_at=retrieved_at, reason="Malformed kline row", fingerprint=fp)
            open_ms = row[0]
            close_ms = row[6]
            if isinstance(open_ms, bool) or not isinstance(open_ms, int) or open_ms <= 0:
                return _unavailable_envelope(meta, data_type="klines", retrieved_at=retrieved_at, reason="Invalid kline open_time", fingerprint=fp)
            if last_open_ms is not None:
                if open_ms == last_open_ms:
                    return _unavailable_envelope(meta, data_type="klines", retrieved_at=retrieved_at, reason="Duplicate kline open_time rejected", fingerprint=fp)
                if open_ms < last_open_ms:
                    return _unavailable_envelope(meta, data_type="klines", retrieved_at=retrieved_at, reason="Out-of-order klines rejected", fingerprint=fp)
            last_open_ms = open_ms
            o, h, l, c = _finite_float(row[1]), _finite_float(row[2]), _finite_float(row[3]), _finite_float(row[4])
            v = _finite_float(row[5], allow_zero=True)
            if None in (o, h, l, c, v) or h < l:  # type: ignore[operator]
                return _unavailable_envelope(meta, data_type="klines", retrieved_at=retrieved_at, reason="Invalid OHLCV values in kline row", fingerprint=fp)
            open_dt, ts_err = _parse_epoch_ms(open_ms, retrieved_at, allow_historical=True)
            if ts_err or open_dt is None:
                return _unavailable_envelope(meta, data_type="klines", retrieved_at=retrieved_at, reason=ts_err or "Invalid kline timestamp", fingerprint=fp)
            bars.append({
                "open_time": _iso(open_dt),
                "close_time_ms": close_ms,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": v,
            })

        latest_event, _ = _parse_epoch_ms(payload[-1][6], retrieved_at, allow_historical=True)
        return _envelope(
            meta,
            data_type="klines",
            status=DataStatus.HISTORICAL,
            event_at=latest_event or retrieved_at,
            retrieved_at=retrieved_at,
            fingerprint=fp,
            diagnostics=["validated:klines", f"interval:{interval}", f"count:{len(bars)}"],
            data={"interval": interval, "bars": bars},
        )

    def fetch_recent_trades(
        self,
        symbol: str,
        *,
        market_type: str = "spot",
        limit: int = 50,
        attested_sources: Iterable[str] = (),
        now: datetime | None = None,
    ) -> dict[str, Any]:
        retrieved_at = now or _utc_now()
        meta = classify_binance_instrument(symbol, market_type)
        base_url = SPOT_BASE_URL if meta["market_type"] == "spot" else FUTURES_BASE_URL
        path = "/api/v3/trades" if meta["market_type"] == "spot" else "/fapi/v1/trades"
        payload, fp, err = self._get_json(meta["provider"], base_url, path, {"symbol": meta["symbol"], "limit": min(max(1, limit), 100)})
        if err or not isinstance(payload, list) or not payload:
            return _unavailable_envelope(meta, data_type="recent_trades", retrieved_at=retrieved_at, reason=err or "Empty recent trades payload", fingerprint=fp)
        trades = []
        latest_dt: datetime | None = None
        for row in payload:
            if not isinstance(row, dict):
                return _unavailable_envelope(meta, data_type="recent_trades", retrieved_at=retrieved_at, reason="Malformed trade row", fingerprint=fp)
            price = _finite_float(row.get("price"))
            qty = _finite_float(row.get("qty"))
            event_dt, ts_err = _parse_epoch_ms(row.get("time"), retrieved_at, allow_historical=True)
            if price is None or qty is None or ts_err or event_dt is None:
                return _unavailable_envelope(meta, data_type="recent_trades", retrieved_at=retrieved_at, reason=ts_err or "Invalid trade price/qty", fingerprint=fp)
            is_buyer_maker = row.get("isBuyerMaker")
            side = "sell" if is_buyer_maker is True else "buy" if is_buyer_maker is False else "unknown"
            trades.append({"id": row.get("id"), "price": price, "qty": qty, "side": side, "event_at": _iso(event_dt)})
            latest_dt = event_dt if latest_dt is None or event_dt > latest_dt else latest_dt
        status = _resolve_status(meta["provider"], attested_sources=attested_sources)
        return _envelope(
            meta,
            data_type="recent_trades",
            status=status,
            event_at=latest_dt,
            retrieved_at=retrieved_at,
            fingerprint=fp,
            diagnostics=["validated:recent_trades", f"count:{len(trades)}"],
            data={"trades": trades},
        )

    def fetch_order_book(
        self,
        symbol: str,
        *,
        market_type: str = "spot",
        limit: int = 20,
        attested_sources: Iterable[str] = (),
        now: datetime | None = None,
    ) -> dict[str, Any]:
        retrieved_at = now or _utc_now()
        meta = classify_binance_instrument(symbol, market_type)
        base_url = SPOT_BASE_URL if meta["market_type"] == "spot" else FUTURES_BASE_URL
        path = "/api/v3/depth" if meta["market_type"] == "spot" else "/fapi/v1/depth"
        payload, fp, err = self._get_json(meta["provider"], base_url, path, {"symbol": meta["symbol"], "limit": min(max(5, limit), 100)})
        if err or not isinstance(payload, dict):
            return _unavailable_envelope(meta, data_type="order_book", retrieved_at=retrieved_at, reason=err or "Invalid order_book payload", fingerprint=fp)
        raw_bids, raw_asks = payload.get("bids"), payload.get("asks")
        if not isinstance(raw_bids, list) or not isinstance(raw_asks, list) or not raw_bids or not raw_asks:
            return _unavailable_envelope(meta, data_type="order_book", retrieved_at=retrieved_at, reason="Order book missing bids or asks", fingerprint=fp)
        bids = []
        asks = []
        for level in raw_bids:
            if not isinstance(level, list) or len(level) < 2:
                return _unavailable_envelope(meta, data_type="order_book", retrieved_at=retrieved_at, reason="Malformed bid level", fingerprint=fp)
            p, q = _finite_float(level[0]), _finite_float(level[1], allow_zero=True)
            if p is None or q is None:
                return _unavailable_envelope(meta, data_type="order_book", retrieved_at=retrieved_at, reason="Non-finite bid level", fingerprint=fp)
            bids.append({"price": p, "qty": q})
        for level in raw_asks:
            if not isinstance(level, list) or len(level) < 2:
                return _unavailable_envelope(meta, data_type="order_book", retrieved_at=retrieved_at, reason="Malformed ask level", fingerprint=fp)
            p, q = _finite_float(level[0]), _finite_float(level[1], allow_zero=True)
            if p is None or q is None:
                return _unavailable_envelope(meta, data_type="order_book", retrieved_at=retrieved_at, reason="Non-finite ask level", fingerprint=fp)
            asks.append({"price": p, "qty": q})
        if asks[0]["price"] < bids[0]["price"]:
            return _unavailable_envelope(meta, data_type="order_book", retrieved_at=retrieved_at, reason="Crossed order book rejected (best ask < best bid)", fingerprint=fp)
        status = _resolve_status(meta["provider"], attested_sources=attested_sources)
        return _envelope(
            meta,
            data_type="order_book",
            status=status,
            event_at=retrieved_at,
            retrieved_at=retrieved_at,
            fingerprint=fp,
            diagnostics=["validated:order_book", "non_crossed_book"],
            data={"last_update_id": payload.get("lastUpdateId"), "bids": bids, "asks": asks},
        )

    def fetch_exchange_metadata(
        self,
        symbol: str,
        *,
        market_type: str = "spot",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        retrieved_at = now or _utc_now()
        meta = classify_binance_instrument(symbol, market_type)
        base_url = SPOT_BASE_URL if meta["market_type"] == "spot" else FUTURES_BASE_URL
        path = "/api/v3/exchangeInfo" if meta["market_type"] == "spot" else "/fapi/v1/exchangeInfo"
        params = {"symbol": meta["symbol"]} if meta["market_type"] == "spot" else None
        payload, fp, err = self._get_json(meta["provider"], base_url, path, params)
        if err or not isinstance(payload, dict):
            return _unavailable_envelope(meta, data_type="exchange_metadata", retrieved_at=retrieved_at, reason=err or "Invalid exchangeInfo payload", fingerprint=fp)
        symbols = payload.get("symbols")
        if not isinstance(symbols, list):
            return _unavailable_envelope(meta, data_type="exchange_metadata", retrieved_at=retrieved_at, reason="exchangeInfo missing symbols list", fingerprint=fp)
        entry = next((s for s in symbols if isinstance(s, dict) and s.get("symbol") == meta["symbol"]), None)
        if entry is None:
            return _unavailable_envelope(meta, data_type="exchange_metadata", retrieved_at=retrieved_at, reason=f"Symbol {meta['symbol']} not found in exchangeInfo", fingerprint=fp)
        server_dt, _ = _parse_epoch_ms(payload.get("serverTime"), retrieved_at, allow_historical=True)
        return _envelope(
            meta,
            data_type="exchange_metadata",
            status=DataStatus.HISTORICAL,
            event_at=server_dt or retrieved_at,
            retrieved_at=retrieved_at,
            fingerprint=fp,
            diagnostics=["validated:exchange_metadata"],
            data={
                "symbol": entry.get("symbol"),
                "status": entry.get("status"),
                "base_asset": entry.get("baseAsset"),
                "quote_asset": entry.get("quoteAsset"),
                "contract_type": entry.get("contractType") or meta["contract_type"],
                "delivery_date": entry.get("deliveryDate"),
            },
        )

    # ------------------------------------------------------------------
    # USD-M Futures-specific market data types
    # ------------------------------------------------------------------

    def fetch_futures_mark_and_funding(
        self,
        symbol: str,
        *,
        attested_sources: Iterable[str] = (),
        now: datetime | None = None,
    ) -> dict[str, Any]:
        retrieved_at = now or _utc_now()
        meta = classify_binance_instrument(symbol, "usdm_futures")
        payload, fp, err = self._get_json(meta["provider"], FUTURES_BASE_URL, "/fapi/v1/premiumIndex", {"symbol": meta["symbol"]})
        if err or not isinstance(payload, dict):
            return _unavailable_envelope(meta, data_type="futures_mark_index_funding", retrieved_at=retrieved_at, reason=err or "Invalid premiumIndex payload", fingerprint=fp)
        if payload.get("symbol") != meta["symbol"]:
            return _unavailable_envelope(meta, data_type="futures_mark_index_funding", retrieved_at=retrieved_at, reason="premiumIndex symbol mismatch", fingerprint=fp)
        mark_price = _finite_float(payload.get("markPrice"))
        index_price = _finite_float(payload.get("indexPrice"))
        funding_rate = _finite_float(payload.get("lastFundingRate"), allow_zero=True, allow_negative=True)
        if mark_price is None or index_price is None or funding_rate is None:
            return _unavailable_envelope(meta, data_type="futures_mark_index_funding", retrieved_at=retrieved_at, reason="Non-finite markPrice, indexPrice, or lastFundingRate", fingerprint=fp)
        event_at, ts_err = _parse_epoch_ms(payload.get("time"), retrieved_at)
        if ts_err:
            return _unavailable_envelope(meta, data_type="futures_mark_index_funding", retrieved_at=retrieved_at, reason=ts_err, fingerprint=fp)
        next_funding_dt, _ = _parse_epoch_ms(payload.get("nextFundingTime"), retrieved_at, allow_historical=True)
        status = _resolve_status(meta["provider"], attested_sources=attested_sources)
        return _envelope(
            meta,
            data_type="futures_mark_index_funding",
            status=status,
            event_at=event_at,
            retrieved_at=retrieved_at,
            fingerprint=fp,
            diagnostics=["validated:futures_mark_index_funding"],
            data={
                "mark_price": mark_price,
                "index_price": index_price,
                "basis": round(mark_price - index_price, 10),
                "last_funding_rate": funding_rate,
                "next_funding_time": _iso(next_funding_dt),
            },
        )

    def fetch_futures_open_interest(
        self,
        symbol: str,
        *,
        attested_sources: Iterable[str] = (),
        now: datetime | None = None,
    ) -> dict[str, Any]:
        retrieved_at = now or _utc_now()
        meta = classify_binance_instrument(symbol, "usdm_futures")
        payload, fp, err = self._get_json(meta["provider"], FUTURES_BASE_URL, "/fapi/v1/openInterest", {"symbol": meta["symbol"]})
        if err or not isinstance(payload, dict):
            return _unavailable_envelope(meta, data_type="futures_open_interest", retrieved_at=retrieved_at, reason=err or "Invalid openInterest payload", fingerprint=fp)
        if payload.get("symbol") != meta["symbol"]:
            return _unavailable_envelope(meta, data_type="futures_open_interest", retrieved_at=retrieved_at, reason="openInterest symbol mismatch", fingerprint=fp)
        oi = _finite_float(payload.get("openInterest"), allow_zero=True)
        if oi is None:
            return _unavailable_envelope(meta, data_type="futures_open_interest", retrieved_at=retrieved_at, reason="Invalid openInterest value", fingerprint=fp)
        event_at, ts_err = _parse_epoch_ms(payload.get("time"), retrieved_at)
        if ts_err:
            return _unavailable_envelope(meta, data_type="futures_open_interest", retrieved_at=retrieved_at, reason=ts_err, fingerprint=fp)
        status = _resolve_status(meta["provider"], attested_sources=attested_sources)
        return _envelope(
            meta,
            data_type="futures_open_interest",
            status=status,
            event_at=event_at,
            retrieved_at=retrieved_at,
            fingerprint=fp,
            diagnostics=["validated:futures_open_interest"],
            data={"open_interest": oi},
        )

    def fetch_futures_historical_stats(
        self,
        symbol: str,
        *,
        period: str = "1h",
        limit: int = 24,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        retrieved_at = now or _utc_now()
        meta = classify_binance_instrument(symbol, "usdm_futures")
        if period not in VALID_HIST_PERIODS:
            return _unavailable_envelope(meta, data_type="futures_historical_stats", retrieved_at=retrieved_at, reason=f"Unsupported period {period!r}")
        payload, fp, err = self._get_json(
            meta["provider"],
            FUTURES_BASE_URL,
            "/futures/data/openInterestHist",
            {"symbol": meta["symbol"], "period": period, "limit": min(max(1, limit), 100)},
        )
        if err or not isinstance(payload, list) or not payload:
            return _unavailable_envelope(meta, data_type="futures_historical_stats", retrieved_at=retrieved_at, reason=err or "Empty openInterestHist payload", fingerprint=fp)
        rows = []
        latest_dt: datetime | None = None
        for row in payload:
            if not isinstance(row, dict):
                return _unavailable_envelope(meta, data_type="futures_historical_stats", retrieved_at=retrieved_at, reason="Malformed openInterestHist row", fingerprint=fp)
            oi = _finite_float(row.get("sumOpenInterest"), allow_zero=True)
            oi_val = _finite_float(row.get("sumOpenInterestValue"), allow_zero=True)
            dt, ts_err = _parse_epoch_ms(row.get("timestamp"), retrieved_at, allow_historical=True)
            if oi is None or oi_val is None or ts_err or dt is None:
                return _unavailable_envelope(meta, data_type="futures_historical_stats", retrieved_at=retrieved_at, reason=ts_err or "Invalid openInterestHist values", fingerprint=fp)
            rows.append({"timestamp": _iso(dt), "sum_open_interest": oi, "sum_open_interest_value": oi_val})
            latest_dt = dt if latest_dt is None or dt > latest_dt else latest_dt
        return _envelope(
            meta,
            data_type="futures_historical_stats",
            status=DataStatus.HISTORICAL,
            event_at=latest_dt,
            retrieved_at=retrieved_at,
            fingerprint=fp,
            diagnostics=["validated:futures_historical_stats", f"period:{period}", f"count:{len(rows)}"],
            data={"period": period, "open_interest_history": rows},
        )


def binance_market_capabilities() -> dict[str, Any]:
    """Capability descriptor wired into adapter_manifest() and /api/terminal/binance/capabilities."""
    return {
        "providers": [SPOT_PROVIDER_NAME, FUTURES_PROVIDER_NAME],
        "separate_from_coingecko": True,
        "credentials_required": False,
        "signed_endpoints_supported": False,
        "spot_data_types": ["ticker_24hr", "book_ticker", "klines", "recent_trades", "order_book", "exchange_metadata"],
        "usdm_futures_data_types": [
            "ticker_24hr",
            "book_ticker",
            "klines",
            "futures_mark_index_funding",
            "futures_open_interest",
            "futures_historical_stats",
            "exchange_metadata",
        ],
        "contract_types": ["spot", "perpetual", "dated_future"],
        "research_only": True,
        "broker_execution": False,
        "real_money": False,
    }
