"""Verified public, keyless backup data sources.

The primary adapters in :mod:`provider_adapters` and
:mod:`exchange_intelligence` remain the preferred path. This module documents
and implements *fallbacks* so a single provider outage does not blank the
terminal. It was written after live probing every endpoint from this host:

* Working keyless sources: Frankfurter, open.er-api.com, Binance, KuCoin,
  Bitfinex, CoinPaprika, CoinGecko, Yahoo chart/futures, World Bank, IMF,
  US Treasury Fiscal Data, Federal Reserve RSS and SEC RSS.
* Not usable here: CoinCap (DNS failure / HTTP 401) and Stooq (returns an HTML
  access-challenge page instead of CSV).

Design rules match the rest of the project:

* Every request goes through :data:`provider_policy.LIMITER`.
* Every observation is labelled ``HISTORICAL``; these sources are not
  attested, so nothing may claim ``LIVE`` or ``DELAYED``.
* A failed fetch returns/raises an explicit error; no price is fabricated.
* Keyless does not mean unrestricted. Licensing and provider terms still apply.
"""
from __future__ import annotations

import json
import math
import urllib.error
import urllib.parse
import urllib.request
from .http_guard import open_no_redirect
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .market_data import DataStatus, MarketDataBatch, OHLCVBar
from .provider_adapters import USER_AGENT, ProviderError

_MAX_BYTES = 4_000_000


@dataclass(frozen=True)
class BackupSource:
    """One public backup source and its honest boundary."""

    category: str
    name: str
    provider: str
    url: str
    data_types: tuple[str, ...]
    keyless: bool
    note: str

    def to_payload(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["data_types"] = list(self.data_types)
        payload["probe_url"] = _PROBE_URLS.get(self.name, self.url)
        return payload


#: Registry of sources verified from this host on 2026-12-06. ``name`` values
#: are stable identifiers, not provider trademarks used as evidence.
BACKUP_SOURCES: tuple[BackupSource, ...] = (
    BackupSource(
        "forex", "frankfurter", "Frankfurter (ECB-derived)",
        "https://api.frankfurter.app", ("reference_rates", "history"), True,
        "ECB-derived daily reference rates. A reference fixing, not executable FX.",
    ),
    BackupSource(
        "forex", "open-er-api", "open.er-api.com",
        "https://open.er-api.com/v6/latest", ("reference_rates",), True,
        "Aggregated reference rates. Verify provider terms before redistribution.",
    ),
    BackupSource(
        "crypto", "binance", "Binance public",
        "https://api.binance.com/api/v3", ("quotes", "klines"), True,
        "Public spot klines including volume. Uses the USDT quote convention.",
    ),
    BackupSource(
        "crypto", "kucoin", "KuCoin public",
        "https://api.kucoin.com/api/v1", ("quotes", "candles"), True,
        "Public spot candles. Uses the USDT quote convention.",
    ),
    BackupSource(
        "crypto", "bitfinex", "Bitfinex public",
        "https://api-pub.bitfinex.com/v2", ("quotes", "candles"), True,
        "Public spot candles. Uses the USD quote convention.",
    ),
    BackupSource(
        "crypto", "coinpaprika", "CoinPaprika",
        "https://api.coinpaprika.com/v1", ("quotes", "metadata"), True,
        "Free public ticker with aggregated cross-venue stats.",
    ),
    BackupSource(
        "crypto", "coingecko", "CoinGecko",
        "https://api.coingecko.com/api/v3", ("quotes", "ohlc"), True,
        "Existing primary crypto source. Public rate limits apply.",
    ),
    BackupSource(
        "commodities", "yahoo-futures", "Yahoo Finance futures",
        "https://query1.finance.yahoo.com/v8/finance/chart",
        ("quotes", "futures_bars"), True,
        "GC=F/SI=F/CL=F and similar futures symbols. Best-effort, not execution-grade.",
    ),
    BackupSource(
        "equities", "yahoo-chart", "Yahoo Finance chart",
        "https://query1.finance.yahoo.com/v8/finance/chart", ("bars",), True,
        "Existing primary US/India equities and index source.",
    ),
    BackupSource(
        "equities", "stooq", "Stooq",
        "https://stooq.com/q/d/l/", ("bars",), True,
        "Public daily CSV when reachable; from this host it returns an HTML challenge.",
    ),
    BackupSource(
        "macro", "worldbank", "World Bank",
        "https://api.worldbank.org/v2", ("economic_series",), True,
        "Free macro indicators. Annual cadence; values can lag the current year.",
    ),
    BackupSource(
        "macro", "imf", "IMF DataMapper",
        "https://www.imf.org/external/datamapper/api/v1", ("economic_series",), True,
        "Free macro series and projections. Annual cadence.",
    ),
    BackupSource(
        "macro", "treasury", "US Treasury Fiscal Data",
        "https://api.fiscaldata.treasury.gov/services/api/fiscal_service",
        ("rates", "fiscal"), True,
        "Official US Treasury interest-rate and fiscal datasets.",
    ),
    BackupSource(
        "news", "federal-reserve-rss", "Federal Reserve RSS",
        "https://www.federalreserve.gov/feeds/press_all.xml", ("headlines",), True,
        "Official RSS. Store metadata and links only.",
    ),
    BackupSource(
        "news", "sec-rss", "SEC RSS",
        "https://www.sec.gov/news/pressreleases.rss", ("headlines",), True,
        "Official RSS. Fair-access user agent and rate policy apply.",
    ),
)


_PROBE_URLS = {
    "frankfurter": "https://api.frankfurter.app/latest?from=EUR&to=USD",
    "open-er-api": "https://open.er-api.com/v6/latest/USD",
    "binance": "https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT",
    "kucoin": "https://api.kucoin.com/api/v1/market/orderbook/level1?symbol=BTC-USDT",
    "bitfinex": "https://api-pub.bitfinex.com/v2/ticker/tBTCUSD",
    "coinpaprika": "https://api.coinpaprika.com/v1/tickers/btc-bitcoin",
    "coingecko": "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd",
    "yahoo-futures": "https://query1.finance.yahoo.com/v8/finance/chart/GC=F?interval=1d&range=5d",
    "yahoo-chart": "https://query1.finance.yahoo.com/v8/finance/chart/AAPL?interval=1d&range=5d",
    "stooq": "https://stooq.com/q/d/l/?s=aapl.us&i=d",
    "worldbank": (
        "https://api.worldbank.org/v2/country/US/indicator/NY.GDP.MKTP.CD"
        "?format=json&per_page=2"
    ),
    "imf": "https://www.imf.org/external/datamapper/api/v1/NGDP_RPCH",
    "treasury": (
        "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/"
        "v2/accounting/od/avg_interest_rates?page%5Bsize%5D=1"
    ),
    "federal-reserve-rss": "https://www.federalreserve.gov/feeds/press_all.xml",
    "sec-rss": "https://www.sec.gov/news/pressreleases.rss",
}


_BACKUP_POLICIES = {
    "frankfurter-public": (1.0, 2, 3600.0),
    "open-er-api-public": (1.0, 1, 900.0),
    "binance-public": (0.5, 2, 10.0),
    "kucoin-public": (0.5, 2, 10.0),
    "bitfinex-public": (0.5, 2, 10.0),
    "coinpaprika-public": (1.0, 1, 30.0),
    "yahoo-futures": (0.25, 4, 30.0),
    "worldbank-public": (1.0, 1, 86400.0),
    "imf-public": (1.0, 1, 86400.0),
    "treasury-fiscal": (1.0, 1, 3600.0),
}


def register_backup_policies() -> None:
    """Add conservative policies for backup providers; idempotent."""
    from .provider_policy import POLICIES, ProviderPolicy

    for name, (interval, burst, ttl) in _BACKUP_POLICIES.items():
        if name not in POLICIES:
            POLICIES[name] = ProviderPolicy(
                name=name, min_interval_seconds=interval, burst=burst,
                cache_ttl_seconds=ttl,
            )


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _positive(value: Any) -> float | None:
    number = _finite(value)
    return number if number is not None and number > 0 else None


def _bar(timestamp: datetime, o: Any, h: Any, l: Any, c: Any, v: Any) -> OHLCVBar | None:
    values = [_positive(o), _positive(h), _positive(l), _positive(c), _finite(v)]
    if any(value is None for value in values):
        return None
    open_, high, low, close, volume = values  # type: ignore[misc]
    if volume < 0:
        return None
    if high < max(open_, low, close) or low > min(open_, high, close):
        return None
    return OHLCVBar(
        timestamp=timestamp, open=open_, high=high, low=low, close=close, volume=volume,
    )


def fetch_limited_json(provider: str, url: str, *, accept: str = "application/json") -> Any:
    """Fetch and parse JSON under the shared provider limiter.

    Single implementation shared by this module and ``macro_backups``
    (previously duplicated bodies with identical timeout, byte cap,
    limiter routing and ``ProviderError`` taxonomy). Characterization
    tests in ``test_public_data_backups.SharedLimitedJsonTests`` pin the
    behaviour of both seams.
    """
    from .provider_policy import LIMITER

    register_backup_policies()

    def call() -> Any:
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Accept": accept}
        )
        try:
            with open_no_redirect(request, timeout=10) as response:
                raw = response.read(_MAX_BYTES)
        except urllib.error.HTTPError as exc:
            detail = f"{provider} returned HTTP {exc.code}"
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            if retry_after:
                detail += f" (Retry-After: {retry_after}s)"
            raise ProviderError(detail) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"{provider} request failed: {exc}") from exc
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderError(f"{provider} returned invalid JSON") from exc

    return LIMITER.call(provider, (provider, url), call)


def _get_json(provider: str, url: str, *, accept: str = "application/json") -> Any:
    """Fetch JSON under the shared limiter. This is the single test seam."""
    return fetch_limited_json(provider, url, accept=accept)


# ---------------------------------------------------------------------------
# Crypto: Binance public klines (fallback for CoinGecko rate limits)
# ---------------------------------------------------------------------------

_BINANCE_SYMBOLS = {
    "BTCUSD": "BTCUSDT", "BTCUSDT": "BTCUSDT",
    "ETHUSD": "ETHUSDT", "ETHUSDT": "ETHUSDT",
    "SOLUSD": "SOLUSDT", "SOLUSDT": "SOLUSDT",
}
_BINANCE_INTERVALS = {"15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d"}


def binance_klines_bars(symbol: str, interval: str = "1d", limit: int = 100) -> MarketDataBatch:
    """Public Binance spot klines as a validated ``MarketDataBatch``.

    Unlike the CoinGecko public OHLC payload, Binance supplies traded volume,
    so ``volume`` is a real provider value here, never a placeholder.
    """
    normalized = symbol.strip().upper()
    pair = _BINANCE_SYMBOLS.get(normalized)
    if pair is None:
        raise ProviderError(f"binance-public has no mapped symbol for {normalized}")
    value = interval.strip().lower()
    if value not in _BINANCE_INTERVALS:
        raise ValueError("interval must be one of 15m,1h,4h,1d")
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    query = urllib.parse.urlencode({
        "symbol": pair, "interval": _BINANCE_INTERVALS[value], "limit": limit,
    })
    payload = _get_json(
        "binance-public", f"https://api.binance.com/api/v3/klines?{query}"
    )
    if not isinstance(payload, list) or not payload:
        raise ProviderError("binance-public returned no usable klines")
    bars: list[OHLCVBar] = []
    for row in payload:
        if not isinstance(row, list) or len(row) < 6:
            continue
        try:
            observed = datetime.fromtimestamp(int(row[0]) / 1000, tz=timezone.utc)
        except (TypeError, ValueError, OverflowError):
            continue
        bar = _bar(observed, row[1], row[2], row[3], row[4], row[5])
        if bar is not None:
            bars.append(bar)
    if not bars:
        raise ProviderError("binance-public returned no valid klines")
    bars.sort(key=lambda item: item.timestamp)
    bars = bars[-limit:]
    return MarketDataBatch(
        symbol=normalized, interval=value, status=DataStatus.HISTORICAL,
        source="binance-public", retrieved_at=datetime.now(timezone.utc), bars=bars,
        warnings=[
            "Backup Binance spot klines; volume is provider-reported.",
            "USDT-quoted pair used as a USD proxy; it is not a USD tape.",
            "Historical research only; no execution-grade claim.",
        ],
    )


@dataclass(frozen=True)
class AggTradePrint:
    """One Binance aggregated trade print (genuine executed trades)."""

    timestamp: datetime
    price: float
    quantity: float
    is_buyer_maker: bool
    agg_id: int | None = None

    @property
    def signed_quantity(self) -> float:
        """Taker-signed quantity: buyer-initiated +, seller-initiated -.

        ``is_buyer_maker`` is Binance's taker-side flag: when the buyer is the
        maker, the taker is the seller, so the print is seller-initiated.
        """
        return -self.quantity if self.is_buyer_maker else self.quantity


def binance_aggtrades(
    symbol: str, limit: int = 1000, *, from_id: int | None = None,
) -> tuple[list[AggTradePrint], dict[str, Any]]:
    """Fetch recent public Binance aggTrades (executed trade prints), keyless.

    Returns validated prints plus provenance. Raises ProviderError/ValueError
    explicitly on failure; no print is ever fabricated. The endpoint returns
    at most 1000 prints per request, so this covers recent trades only --
    a short-horizon sample, not a full daily tape.
    """
    normalized = symbol.strip().upper()
    pair = _BINANCE_SYMBOLS.get(normalized)
    if pair is None:
        raise ProviderError(f"binance-public aggTrades has no mapped symbol for {normalized}")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    if from_id is not None and (isinstance(from_id, bool) or not isinstance(from_id, int) or from_id < 0):
        raise ValueError("from_id must be a non-negative integer")
    query_params: dict[str, Any] = {"symbol": pair, "limit": limit}
    if from_id is not None:
        query_params["fromId"] = from_id
    query = urllib.parse.urlencode(query_params)
    payload = _get_json(
        "binance-public", f"https://api.binance.com/api/v3/aggTrades?{query}"
    )
    if not isinstance(payload, list) or not payload:
        raise ProviderError("binance-public returned no usable aggTrades")
    trades: list[AggTradePrint] = []
    seen_ids: set[int] = set()
    for row in payload:
        if not isinstance(row, dict):
            continue
        price, quantity = _positive(row.get("p")), _positive(row.get("q"))
        is_buyer_maker = row.get("m")
        if price is None or quantity is None or not isinstance(is_buyer_maker, bool):
            continue
        raw_ts = row.get("T")
        if isinstance(raw_ts, bool) or not isinstance(raw_ts, (int, float)):
            continue
        try:
            observed = datetime.fromtimestamp(float(raw_ts) / 1000, tz=timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            continue
        raw_id = row.get("a")
        agg_id = raw_id if isinstance(raw_id, int) and not isinstance(raw_id, bool) else None
        if agg_id is not None:
            if agg_id in seen_ids:
                continue
            seen_ids.add(agg_id)
        trades.append(AggTradePrint(
            timestamp=observed, price=price, quantity=quantity,
            is_buyer_maker=is_buyer_maker, agg_id=agg_id,
        ))
    if not trades:
        raise ProviderError("binance-public returned no valid aggTrades")
    trades.sort(key=lambda t: (t.timestamp, t.agg_id or 0))
    trades = trades[-limit:]
    retrieved_at = datetime.now(timezone.utc)
    provenance = {
        "provider": "binance-public",
        "endpoint": "/api/v3/aggTrades",
        "symbol": pair,
        "source_symbol": normalized,
        "retrieved_at": retrieved_at.isoformat(),
        "trade_count": len(trades),
        "first_trade_at": trades[0].timestamp.isoformat(),
        "last_trade_at": trades[-1].timestamp.isoformat(),
        "data_status": "HISTORICAL",
        "warnings": [
            "Public aggTrades prints; taker side derived from the isBuyerMaker flag.",
            "Recent prints only (endpoint caps at 1000/request); not a full daily tape.",
            "Historical research only; no execution-grade claim.",
        ],
    }
    return trades, provenance


# ---------------------------------------------------------------------------
# Forex: Frankfurter daily reference history (fallback for ECB)
# ---------------------------------------------------------------------------

def frankfurter_bars(symbol: str, interval: str = "1d", limit: int = 100) -> MarketDataBatch:
    """Daily reference fixings from Frankfurter (ECB-derived), as honest bars.

    Frankfurter publishes one rate per business day. A bar with
    open=high=low=close represents that single fixing, never an intraday range.
    """
    text = "".join(ch for ch in symbol.strip().upper() if ch.isalpha())
    if len(text) != 6:
        raise ProviderError("forex symbol must be a six-letter currency pair")
    if interval.strip().lower() != "1d":
        raise ValueError("Frankfurter backup supports only the 1d interval")
    if not 1 <= limit <= 5000:
        raise ValueError("limit must be between 1 and 5000")
    base, quote = text[:3], text[3:]
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=max(120, limit * 2))
    url = (
        f"https://api.frankfurter.app/{start.isoformat()}..{end.isoformat()}"
        f"?from={urllib.parse.quote(base)}&to={urllib.parse.quote(quote)}"
    )
    payload = _get_json("frankfurter-public", url)
    rates = payload.get("rates") if isinstance(payload, dict) else None
    if not isinstance(rates, dict):
        raise ProviderError("frankfurter-public returned no rate table")
    bars: list[OHLCVBar] = []
    for day, row in rates.items():
        if not isinstance(row, dict):
            continue
        value = _positive(row.get(quote))
        if value is None:
            continue
        try:
            observed = datetime.fromisoformat(str(day)).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        bar = _bar(observed, value, value, value, value, 0)
        if bar is not None:
            bars.append(bar)
    if not bars:
        raise ProviderError(f"frankfurter-public returned no usable {text} fixings")
    bars.sort(key=lambda item: item.timestamp)
    bars = bars[-limit:]
    return MarketDataBatch(
        symbol=text, interval="1d", status=DataStatus.HISTORICAL,
        source="frankfurter-public", retrieved_at=datetime.now(timezone.utc), bars=bars,
        warnings=[
            "Backup Frankfurter reference fixings, derived from ECB data.",
            "open=high=low=close is a single published fixing, not an intraday range.",
            "A reference fixing is informational; it is not an executable price.",
        ],
    )


# ---------------------------------------------------------------------------
# Commodities: explicit listed futures, never a spot substitute
# ---------------------------------------------------------------------------

#: Only contract-month futures are mapped. Spot/reference symbols such as
#: XAUUSD or WTI are deliberately absent: a future is not interchangeable with
#: spot, and silently substituting one would be a fabricated identity.
_FUTURES_CONTRACTS: dict[str, tuple[str, str, str]] = {
    "GC=F": (
        "Gold futures (front month)", "USD per troy ounce",
        "COMEX gold futures; not spot gold.",
    ),
    "SI=F": (
        "Silver futures (front month)", "USD per troy ounce",
        "COMEX silver futures; not spot silver.",
    ),
    "CL=F": (
        "WTI crude oil futures (front month)", "USD per barrel",
        "NYMEX WTI futures; not the WTI reference series.",
    ),
    "BZ=F": (
        "Brent crude oil futures (front month)", "USD per barrel",
        "ICE Brent futures; not the Brent reference series.",
    ),
    "NG=F": (
        "Natural gas futures (front month)", "USD per MMBtu",
        "NYMEX natural gas futures contract.",
    ),
    "HG=F": (
        "Copper futures (front month)", "USD per pound",
        "COMEX copper futures contract.",
    ),
}


def yahoo_futures_quote(symbol: str) -> MarketQuote:
    """One public Yahoo futures quote, explicitly labelled as a future.

    Unmapped symbols (including every spot reference) return UNAVAILABLE with a
    reason rather than being mapped to a nearby future. The provider does not
    publish bid/ask in this payload, so bid/ask stay ``None`` instead of being
    invented from the last price.
    """
    from .market_quotes import MarketQuote, unavailable_quote

    requested = symbol.strip().upper()
    retrieved_at = datetime.now(timezone.utc)
    contract = _FUTURES_CONTRACTS.get(requested)
    generic_name = contract[0] if contract else f"{requested} futures"
    if contract is None:
        return unavailable_quote(
            symbol=requested, name=generic_name, asset_class="commodities",
            market_group="commodities", exchange="Unmapped venue", currency="USD",
            source="yahoo-futures", timestamp=retrieved_at, instrument_id=requested,
            reason=(
                "no verified futures mapping for this symbol; spot and futures "
                "are not interchangeable, so no substitute price is generated"
            ),
        )
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + urllib.parse.quote(requested, safe="")
        + "?interval=1d&range=5d"
    )
    try:
        payload = _get_json("yahoo-futures", url)
        result = payload.get("chart", {}).get("result", [None])[0]
        meta = result.get("meta") if isinstance(result, dict) else None
        if not isinstance(meta, dict):
            raise ProviderError("yahoo-futures returned no instrument metadata")
        if meta.get("instrumentType") != "FUTURE":
            raise ProviderError("yahoo-futures symbol is not a listed future")
        returned = str(meta.get("symbol") or "").strip().upper()
        if returned != requested:
            raise ProviderError(
                f"yahoo-futures symbol mismatch: expected {requested}, received {returned or 'missing'}"
            )
        last = _positive(meta.get("regularMarketPrice"))
        if last is None:
            raise ProviderError("yahoo-futures returned no usable market price")
        stamp = _finite(meta.get("regularMarketTime"))
        if stamp is None or stamp <= 0:
            raise ProviderError("yahoo-futures returned no usable event timestamp")
        # Yahoo chart metadata publishes regularMarketTime in Unix seconds.
        observed = datetime.fromtimestamp(stamp, tz=timezone.utc)
        if observed > retrieved_at:
            raise ProviderError("yahoo-futures event timestamp is in the future")
        bid = _positive(meta.get("bid"))
        ask = _positive(meta.get("ask"))
        if bid is not None and ask is not None and bid > ask:
            raise ProviderError("yahoo-futures returned a crossed market")
        exchange = str(meta.get("fullExchangeName") or meta.get("exchangeName") or "Unmapped venue")
        currency = str(meta.get("currency") or "USD")
        short_name = str(meta.get("shortName") or generic_name)
        timezone_name = meta.get("exchangeTimezoneName")
        if not isinstance(timezone_name, str) or not timezone_name.strip():
            timezone_name = None
        return MarketQuote(
            symbol=requested,
            name=f"{short_name} ({contract[0]})"[:160],
            asset_class="commodities", market_group="commodities",
            exchange=exchange[:64], currency=currency[:12],
            instrument_id=requested, price_unit=contract[1][:80],
            benchmark=contract[2][:120],
            last=last, bid=bid, ask=ask,
            timestamp=observed, retrieved_at=retrieved_at,
            status=DataStatus.HISTORICAL, source="yahoo-futures",
            quote_type="last_trade", exchange_timezone=timezone_name,
        )
    except (ProviderError, ValueError, TypeError, OverflowError, KeyError, IndexError) as exc:
        return unavailable_quote(
            symbol=requested, name=generic_name, asset_class="commodities",
            market_group="commodities", exchange="Unmapped venue", currency="USD",
            source="yahoo-futures", timestamp=retrieved_at, instrument_id=requested,
            reason=str(exc)[:400],
        )


# ---------------------------------------------------------------------------
# Manifest and live probe
# ---------------------------------------------------------------------------

def backup_manifest() -> dict[str, Any]:
    """Static catalogue of backup sources. Never performs network I/O."""
    categories: dict[str, list[dict[str, Any]]] = {}
    for source in BACKUP_SOURCES:
        categories.setdefault(source.category, []).append(source.to_payload())
    return {
        "mode": "public_keyless_backup_sources",
        "verified_on": "2026-12-06",
        "categories": categories,
        "sources": [source.to_payload() for source in BACKUP_SOURCES],
        "count": len(BACKUP_SOURCES),
        "all_keyless": all(source.keyless for source in BACKUP_SOURCES),
        "note": (
            "Keyless and publicly reachable does not mean unrestricted. "
            "Preserve provenance and verify each provider's terms before "
            "redistribution. Failed sources are reported, never filled."
        ),
    }


def _probe_one(source: BackupSource, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        _PROBE_URLS.get(source.name, source.url),
        headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
    )
    try:
        with open_no_redirect(request, timeout=timeout) as response:
            response.read(512)
            return {
                "name": source.name, "category": source.category,
                "status": "reachable", "http_status": response.status,
            }
    except urllib.error.HTTPError as exc:
        return {
            "name": source.name, "category": source.category,
            "status": "unavailable", "http_status": exc.code,
        }
    except Exception as exc:  # noqa: BLE001 - probe must never raise
        return {
            "name": source.name, "category": source.category,
            "status": "unavailable", "http_status": None, "reason": str(exc)[:200],
        }


def probe_backup_sources(timeout: float = 8.0, max_workers: int = 8) -> dict[str, Any]:
    """Bounded, concurrent reachability probe. Never invents availability."""
    if not 1 <= timeout <= 30:
        raise ValueError("timeout must be between 1 and 30")
    if not 1 <= max_workers <= 16:
        raise ValueError("max_workers must be between 1 and 16")
    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(_probe_one, source, timeout): source for source in BACKUP_SOURCES
        }
        for future in as_completed(futures):
            results.append(future.result())
    order = {source.name: index for index, source in enumerate(BACKUP_SOURCES)}
    results.sort(key=lambda row: order.get(row["name"], 0))
    reachable = sum(1 for row in results if row["status"] == "reachable")
    return {
        "mode": "public_backup_source_probe",
        "results": results,
        "reachable": reachable,
        "unavailable": len(results) - reachable,
        "count": len(results),
        "note": "Reachability is not an entitlement or a price feed.",
    }
