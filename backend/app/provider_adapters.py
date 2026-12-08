"""Multi-market provider adapters behind one normalized contract.

Each adapter covers exactly one first-class research domain:

============================  ====================  ==============================
Market group                  Adapter               Native observation
============================  ====================  ==============================
``us``                        ``yahoo-us-equities`` NYSE/NASDAQ/ETF/index daily bars
``india``                     ``yahoo-india-nse-bse`` NSE ``.NS`` / BSE ``.BO`` series
``forex``                     ``ecb-reference-rates`` ECB daily reference fixing
``crypto``                    ``coingecko-public``  public spot snapshot
``commodities``                ``siftingio-commodities`` authenticated reference quote
============================  ====================  ==============================

Design rules enforced here, not left to callers:

* **No fabricated prices.** A failed, unparsable or unlicensed fetch returns an
  explicit ``UNAVAILABLE`` quote carrying the reason. It never returns a zero,
  a cached guess or a synthetic number.
* **Attestation decides the label.** An adapter declares the best label it can
  honestly support (``preferred_status``). It may only *claim* ``LIVE`` or
  ``DELAYED`` when the operator has attested that source name. Otherwise the
  same observation is labelled ``HISTORICAL``. Labels are never self-assigned.
* **Event time and ingestion time stay separate.** Every quote keeps the
  provider's own observation timestamp alongside ``retrieved_at``.
* **Credentials stay server-side.** The SiftingIO commodity adapter reads
  ``SIFTING_API_KEY`` only from the backend environment and never serializes it.

Network access is confined to ``_get_json``/``_get_text`` so tests can patch a
single seam per adapter and never touch the internet.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

from .market_data import DataStatus
from .market_quotes import MARKET_GROUPS, MarketQuote, unavailable_quote

USER_AGENT = "MARKET-MIND-AI research adapter/1.0 (+research-only)"
MAX_RESPONSE_BYTES = 4_000_000


class ProviderError(RuntimeError):
    """Raised for provider transport/parse failures; never leaks a URL secret."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


@dataclass(frozen=True)
class ProviderCapability:
    """Declared, testable facts about one adapter."""

    name: str
    market_group: str
    asset_classes: tuple[str, ...]
    native_granularity: str
    preferred_status: DataStatus
    requires_attestation: bool
    licensing_note: str
    limitations: tuple[str, ...] = ()
    credentials_required: bool = False
    observations: tuple[str, ...] = ()
    access_mode: str = "official_public_rest"
    documentation_url: str | None = None

    def to_payload(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "market_group": self.market_group,
            "asset_classes": list(self.asset_classes),
            "native_granularity": self.native_granularity,
            "preferred_status": self.preferred_status.value,
            "requires_attestation": self.requires_attestation,
            "licensing_note": self.licensing_note,
            "limitations": list(self.limitations),
            "credentials_required": self.credentials_required,
            "observations": list(self.observations),
            "access_mode": self.access_mode,
            "documentation_url": self.documentation_url,
        }


class _HttpAdapter:
    """Shared, mockable HTTP seam. Public endpoints only, no credentials."""

    capability: ProviderCapability
    timeout_seconds: float = 10.0

    def __init__(self, timeout_seconds: float = 10.0) -> None:
        if not 1 <= timeout_seconds <= 30:
            raise ValueError("timeout_seconds must be between 1 and 30")
        self.timeout_seconds = timeout_seconds

    # -- transport -------------------------------------------------------
    def _raw_get(self, url: str, *, accept: str) -> str:
        """One actual HTTP request. Never called directly by application code."""
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Accept": accept}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read(MAX_RESPONSE_BYTES)
        except urllib.error.HTTPError as exc:
            # Surface the provider's own Retry-After so an operator can tell a
            # rate limit from an outage. The limiter then honours it literally.
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            detail = f"{self.capability.name} returned HTTP {exc.code}"
            if retry_after:
                detail += f" (Retry-After: {retry_after}s)"
            raise ProviderError(detail) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"{self.capability.name} request failed: {exc}") from exc
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProviderError(f"{self.capability.name} returned non-UTF-8 data") from exc

    def _get(self, url: str, *, accept: str) -> str:
        """Fetch under the declared per-provider pacing, retry and cache policy.

        Tests patch this method, bypassing transport. Production callers always
        pass through the limiter, so a 429 can never be retried around a
        provider's Retry-After deadline.
        """
        from .provider_policy import LIMITER

        return LIMITER.call(
            self.capability.name, (self.capability.name, url, accept),
            lambda: self._raw_get(url, accept=accept),
        )

    def _get_json(self, url: str) -> Any:
        body = self._get(url, accept="application/json")
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise ProviderError(f"{self.capability.name} returned invalid JSON") from exc

    # -- status selection ------------------------------------------------
    def resolve_status(
        self, attested_sources: Iterable[str], *, preferred: DataStatus | None = None
    ) -> DataStatus:
        """Return the strongest label this observation may honestly carry.

        An unattested source can never claim LIVE/DELAYED, so the observation
        degrades to HISTORICAL rather than being dressed up.
        """
        attested = {value.strip().lower() for value in attested_sources if value and value.strip()}
        wanted = preferred or self.capability.preferred_status
        if wanted in (DataStatus.LIVE, DataStatus.DELAYED):
            if self.capability.name.lower() in attested:
                return wanted
            return DataStatus.HISTORICAL
        return wanted

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _finite(value: Any) -> float | None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) else None

    def _quote(self, **kwargs: Any) -> MarketQuote:
        return MarketQuote(**kwargs)

    def unavailable(self, *, reason: str, **kwargs: Any) -> MarketQuote:
        """Build an UNAVAILABLE quote attributed to this adapter."""
        return unavailable_quote(source=self.capability.name, reason=reason, **kwargs)


# ---------------------------------------------------------------------------
# United States: Yahoo chart endpoint (historical OHLCV only)
# ---------------------------------------------------------------------------

_US_SYMBOL_MAP = {
    "SPX": "^GSPC",
    "NDX": "^NDX",
    "US10Y": "^TNX",
    "SPY": "SPY",
    "QQQ": "QQQ",
}


class UsEquitiesAdapter(_HttpAdapter):
    """Best-effort Yahoo chart close. It is never a live quote endpoint."""

    capability = ProviderCapability(
        name="yahoo-us-equities",
        market_group="us",
        asset_classes=("equities", "funds", "indices"),
        native_granularity="1d",
        preferred_status=DataStatus.HISTORICAL,
        requires_attestation=False,
        licensing_note=(
            "Community-facing Yahoo chart endpoint. Best-effort and unofficial; "
            "historical closes only, with no redistribution licence assertion."
        ),
        limitations=(
            "Daily close/history only; not an intraday or live quote.",
            "Unofficial endpoint; upstream availability and terms can change.",
            "Not execution-grade and not a licensed real-time feed.",
        ),
        observations=("historical_daily_ohlcv", "previous_close"),
        access_mode="unofficial_public_http",
        documentation_url=None,
    )

    def provider_symbol(self, symbol: str) -> str:
        normalized = symbol.strip().upper()
        return _US_SYMBOL_MAP.get(normalized, normalized)

    def _chart_url(self, provider_symbol: str) -> str:
        encoded = urllib.parse.quote(provider_symbol, safe="")
        query = urllib.parse.urlencode({"interval": "1d", "range": "5d", "events": "history"})
        return f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?{query}"

    def fetch_quote(
        self, *, symbol: str, name: str, asset_class: str = "equity",
        exchange: str = "NASDAQ", currency: str = "USD",
        attested_sources: Iterable[str] = (), instrument_id: str | None = None,
    ) -> MarketQuote:
        retrieved_at = _utc_now()
        try:
            payload = self._get_json(self._chart_url(self.provider_symbol(symbol)))
            timestamp, close, previous, tz_name = _parse_yahoo_daily(payload)
        except ProviderError as exc:
            return self.unavailable(
                symbol=symbol, name=name, asset_class=asset_class,
                market_group="us", exchange=exchange, currency=currency,
                reason=str(exc), timestamp=retrieved_at, instrument_id=instrument_id,
            )
        change = None
        if previous and previous > 0:
            change = round((close - previous) / previous * 100, 4)
        return self._quote(
            symbol=symbol, name=name, asset_class=asset_class, market_group="us",
            exchange=exchange, currency=currency, instrument_id=instrument_id,
            last=close, change_pct=change, timestamp=timestamp,
            retrieved_at=retrieved_at, status=DataStatus.HISTORICAL,
            source=self.capability.name, quote_type="close",
            exchange_timezone=tz_name,
            attested_sources=frozenset(attested_sources),
        )


def _parse_yahoo_daily(payload: Any) -> tuple[datetime, float, float | None, str | None]:
    """Return (event time, last close, previous close, IANA exchange timezone)."""
    try:
        result = payload["chart"]["result"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise ProviderError("US provider returned no chart result") from exc
    tz_name = (result.get("meta") or {}).get("exchangeTimezoneName")
    if isinstance(tz_name, str) and tz_name.strip():
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(tz_name.strip())
            tz_name = tz_name.strip()
        except (ZoneInfoNotFoundError, ValueError):
            tz_name = None
    else:
        tz_name = None
    stamps = result.get("timestamp") or []
    quote = (result.get("indicators", {}).get("quote") or [{}])[0]
    closes = quote.get("close") or []
    pairs: list[tuple[datetime, float]] = []
    for index, stamp in enumerate(stamps):
        if index >= len(closes):
            break
        value = closes[index]
        if value is None or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            continue
        pairs.append((datetime.fromtimestamp(int(stamp), tz=timezone.utc), float(value)))
    if not pairs:
        raise ProviderError("US provider returned no usable daily close")
    pairs.sort(key=lambda item: item[0])
    previous = pairs[-2][1] if len(pairs) >= 2 else None
    return pairs[-1][0], pairs[-1][1], previous, tz_name


# ---------------------------------------------------------------------------
# India: Yahoo chart endpoint with NSE (.NS) / BSE (.BO) suffixes
# ---------------------------------------------------------------------------

_INDIA_SYMBOL_MAP = {
    "NIFTY50": "^NSEI",
    "NIFTYBANK": "^NSEBANK",
    "SENSEX": "^BSESN",
}


class IndiaEquitiesAdapter(_HttpAdapter):
    """NSE/BSE equities and indices via Yahoo's exchange-suffixed symbols."""

    capability = ProviderCapability(
        name="yahoo-india-nse-bse",
        market_group="india",
        asset_classes=("equities", "indices"),
        native_granularity="1d",
        preferred_status=DataStatus.HISTORICAL,
        requires_attestation=False,
        licensing_note=(
            "NSE and BSE publish distinct real-time, snapshot, end-of-day and "
            "historical products under their own data policy. A public webpage "
            "or an unofficial endpoint is not redistribution permission; "
            "daily close/history only; it must not be presented as an intraday quote."
        ),
        limitations=(
            "Yahoo coverage of Indian symbols is incomplete and unofficial.",
            "This chart adapter returns historical daily closes only, not a live quote.",
            "NSE/BSE session, holiday and corporate-action handling is not applied.",
            "Symbol suffixes are a provider convention, not an exchange identity.",
        ),
        observations=("historical_daily_ohlcv", "previous_close"),
        access_mode="unofficial_public_http",
        documentation_url=None,
    )

    def provider_symbol(self, symbol: str, exchange: str = "NSE") -> str:
        normalized = symbol.strip().upper()
        if normalized in _INDIA_SYMBOL_MAP:
            return _INDIA_SYMBOL_MAP[normalized]
        suffix = ".BO" if exchange.strip().upper() == "BSE" else ".NS"
        return normalized + suffix

    def _chart_url(self, provider_symbol: str) -> str:
        encoded = urllib.parse.quote(provider_symbol, safe="")
        query = urllib.parse.urlencode({"interval": "1d", "range": "5d", "events": "history"})
        return f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?{query}"

    def fetch_quote(
        self, *, symbol: str, name: str, asset_class: str = "equity",
        exchange: str = "NSE", currency: str = "INR",
        attested_sources: Iterable[str] = (), instrument_id: str | None = None,
    ) -> MarketQuote:
        retrieved_at = _utc_now()
        try:
            payload = self._get_json(self._chart_url(self.provider_symbol(symbol, exchange)))
            timestamp, close, previous, tz_name = _parse_yahoo_daily(payload)
        except ProviderError as exc:
            return self.unavailable(
                symbol=symbol, name=name, asset_class=asset_class,
                market_group="india", exchange=exchange, currency=currency,
                reason=str(exc), timestamp=retrieved_at, instrument_id=instrument_id,
            )
        status = DataStatus.HISTORICAL
        change = round((close - previous) / previous * 100, 4) if previous and previous > 0 else None
        return self._quote(
            symbol=symbol, name=name, asset_class=asset_class, market_group="india",
            exchange=exchange, currency=currency, instrument_id=instrument_id,
            last=close, change_pct=change, timestamp=timestamp,
            retrieved_at=retrieved_at, status=status,
            source=self.capability.name, quote_type="close",
            exchange_timezone=tz_name,
            attested_sources=frozenset(attested_sources),
        )


# ---------------------------------------------------------------------------
# Forex: ECB daily euro reference rates (reference fixing, never tradable)
# ---------------------------------------------------------------------------

class EcbForexAdapter(_HttpAdapter):
    """ECB euro reference rates: a daily reference fixing, not a tradable quote."""

    capability = ProviderCapability(
        name="ecb-reference-rates",
        market_group="forex",
        asset_classes=("fx",),
        native_granularity="1d",
        preferred_status=DataStatus.HISTORICAL,
        requires_attestation=False,
        licensing_note=(
            "ECB reference rates are published for information and are not "
            "executable prices. OTC FX has no consolidated tape; this adapter "
            "never claims a tradable bid/ask."
        ),
        limitations=(
            "One fixing per business day; no intraday observation.",
            "Quoted against EUR, so cross rates are derived by division.",
            "Not a dealer quote and not suitable for execution.",
        ),
        observations=("daily_reference_rate",),
        access_mode="official_public_sdmx",
        documentation_url="https://data.ecb.europa.eu/help/api/overview",
    )

    def _url(self, currency: str) -> str:
        code = currency.strip().upper()
        series = f"D.{code}.EUR.SP00.A"
        query = urllib.parse.urlencode({"format": "csvdata", "lastNObservations": "2"})
        return f"https://data-api.ecb.europa.eu/service/data/EXR/{series}?{query}"

    def fetch_quote(
        self, *, symbol: str, name: str, currency: str = "USD",
        exchange: str = "OTC", asset_class: str = "fx",
        attested_sources: Iterable[str] = (),
        instrument_id: str | None = None,
    ) -> MarketQuote:
        retrieved_at = _utc_now()
        pair = _split_fx_pair(symbol)
        if pair is None:
            return self.unavailable(
                symbol=symbol, name=name, asset_class=asset_class, market_group="forex",
                exchange=exchange, currency=currency,
                reason="symbol is not a six-letter currency pair",
                timestamp=retrieved_at, instrument_id=instrument_id,
            )
        base, quote_currency = pair
        try:
            rate, observed_on = self._fetch_rate(base, quote_currency)
        except ProviderError as exc:
            return self.unavailable(
                symbol=symbol, name=name, asset_class=asset_class, market_group="forex",
                exchange=exchange, currency=quote_currency,
                reason=str(exc), timestamp=retrieved_at, instrument_id=instrument_id,
            )
        status = self.resolve_status(attested_sources)
        return self._quote(
            symbol=symbol, name=name, asset_class=asset_class, market_group="forex",
            exchange=exchange, currency=quote_currency, instrument_id=instrument_id,
            last=rate, timestamp=observed_on, retrieved_at=retrieved_at,
            status=status, source=self.capability.name, quote_type="reference",
            # ECB publishes a DATE, not a timezone-bearing instant. We carry no
            # IANA timezone claim: a reference fixing has no exchange session,
            # and inventing one would be false precision.
            exchange_timezone=None,
            attested_sources=frozenset(attested_sources),
        )

    def _fetch_rate(self, base: str, quote_currency: str) -> tuple[float, datetime]:
        """Return the pair rate using EUR as the pivot currency."""
        if base == "EUR" and quote_currency == "EUR":
            raise ProviderError("EUR/EUR is not a currency pair")
        if quote_currency == "EUR":
            # ECB quotes CCY per EUR, so EUR/CCY is the reciprocal.
            per_eur, observed_on = self._per_eur(base)
            return 1.0 / per_eur, observed_on
        if base == "EUR":
            return self._per_eur(quote_currency)
        base_per_eur, base_time = self._per_eur(base)
        quote_per_eur, quote_time = self._per_eur(quote_currency)
        return quote_per_eur / base_per_eur, min(base_time, quote_time)

    def _per_eur(self, currency: str) -> tuple[float, datetime]:
        body = self._get(self._url(currency), accept="text/csv")
        rows = [row for row in csv.DictReader(io.StringIO(body))]
        if not rows:
            raise ProviderError(f"ECB returned no observations for {currency.upper()}")
        latest = rows[-1]
        value = self._finite(latest.get("OBS_VALUE"))
        if value is None or value <= 0:
            raise ProviderError(f"ECB returned a non-positive rate for {currency.upper()}")
        period = (latest.get("TIME_PERIOD") or "").strip()
        try:
            observed_on = datetime.fromisoformat(period).replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise ProviderError("ECB returned an unparsable reference date") from exc
        return value, observed_on


def _split_fx_pair(symbol: str) -> tuple[str, str] | None:
    text = "".join(ch for ch in symbol.strip().upper() if ch.isalpha())
    if len(text) != 6:
        return None
    return text[:3], text[3:]


# ---------------------------------------------------------------------------
# Crypto: CoinGecko aggregated spot snapshot (exchange quotes are separate)
# ---------------------------------------------------------------------------

_CRYPTO_ID_MAP = {
    "BTCUSD": ("bitcoin", "USD"),
    "BTCUSDT": ("bitcoin", "USD"),
    "ETHUSD": ("ethereum", "USD"),
    "ETHUSDT": ("ethereum", "USD"),
    "SOLUSD": ("solana", "USD"),
}


class CoinGeckoCryptoAdapter(_HttpAdapter):
    """Aggregated public spot reference prices; not a single-venue tape."""

    capability = ProviderCapability(
        name="coingecko-public",
        market_group="crypto",
        asset_classes=("digital_assets",),
        native_granularity="snapshot",
        preferred_status=DataStatus.DELAYED,
        requires_attestation=True,
        licensing_note=(
            "CoinGecko public API with rate limits and terms that vary by plan. "
            "Aggregated across venues, not a single-venue order book."
        ),
        limitations=(
            "Aggregated cross-venue reference price; not one exchange's tape.",
            "No bid/ask, depth or trade classification is provided.",
            "Public rate limits apply; repeated polling may be throttled.",
        ),
        observations=("aggregated_spot_reference",),
        access_mode="official_public_rest",
        documentation_url="https://docs.coingecko.com/",
    )

    def coin_id(self, symbol: str) -> str | None:
        entry = _CRYPTO_ID_MAP.get(symbol.strip().upper())
        return entry[0] if entry else None

    def _batch_url(self) -> str:
        ids = ",".join(sorted({value[0] for value in _CRYPTO_ID_MAP.values()}))
        query = urllib.parse.urlencode({
            "ids": ids, "vs_currencies": "usd", "include_last_updated_at": "true",
        })
        return f"https://api.coingecko.com/api/v3/simple/price?{query}"

    def fetch_quote(
        self, *, symbol: str, name: str, asset_class: str = "spot_crypto",
        exchange: str = "Multi-venue", currency: str = "USD",
        attested_sources: Iterable[str] = (), instrument_id: str | None = None,
    ) -> MarketQuote:
        retrieved_at = _utc_now()
        coin_id = self.coin_id(symbol)
        if coin_id is None:
            return self.unavailable(
                symbol=symbol, name=name, asset_class=asset_class, market_group="crypto",
                exchange=exchange, currency=currency,
                reason="symbol is not mapped to a public CoinGecko asset id",
                timestamp=retrieved_at, instrument_id=instrument_id,
            )
        try:
            payload = self._get_json(self._batch_url())
            entry = payload.get(coin_id) or {}
            price = self._finite(entry.get("usd"))
            stamp = self._finite(entry.get("last_updated_at"))
            if price is None or price <= 0:
                raise ProviderError(f"crypto provider returned no USD price for {coin_id}")
            if stamp is None:
                raise ProviderError("crypto provider omitted the observation timestamp")
            observed_at = datetime.fromtimestamp(int(stamp), tz=timezone.utc)
            if observed_at > retrieved_at:
                observed_at = retrieved_at
        except (ProviderError, ValueError, OverflowError, TypeError) as exc:
            return self.unavailable(
                symbol=symbol, name=name, asset_class=asset_class, market_group="crypto",
                exchange=exchange, currency=currency,
                reason=str(exc), timestamp=retrieved_at, instrument_id=instrument_id,
            )
        status = self.resolve_status(attested_sources)
        return self._quote(
            symbol=symbol, name=name, asset_class=asset_class, market_group="crypto",
            exchange=exchange, currency="USD", instrument_id=instrument_id,
            last=price, timestamp=observed_at, retrieved_at=retrieved_at,
            status=status, source=self.capability.name, quote_type="mid",
            attested_sources=frozenset(attested_sources),
        )


# ---------------------------------------------------------------------------
# Binance: exchange-specific public Spot price snapshot
# ---------------------------------------------------------------------------

_BINANCE_SYMBOL_MAP = {
    "BTCUSD": ("BTCUSDT", "USDT"),
    "BTCUSDT": ("BTCUSDT", "USDT"),
    "ETHUSD": ("ETHUSDT", "USDT"),
    "ETHUSDT": ("ETHUSDT", "USDT"),
    "SOLUSD": ("SOLUSDT", "USDT"),
    "SOLUSDT": ("SOLUSDT", "USDT"),
}


class BinanceCryptoAdapter(_HttpAdapter):
    """Read-only Binance public Spot price snapshot; not a timestamped trade."""

    capability = ProviderCapability(
        name="binance-public-crypto",
        market_group="crypto",
        asset_classes=("digital_assets",),
        native_granularity="spot_price_snapshot",
        preferred_status=DataStatus.HISTORICAL,
        requires_attestation=False,
        licensing_note=(
            "Public Binance Spot market-data endpoint only. Display and "
            "redistribution terms require separate review."
        ),
        limitations=(
            "Spot symbols only; no futures, account, order or signing endpoints.",
            "USD aliases resolve to USDT markets; USDT is not literal USD.",
            "REST price snapshot has no exchange event timestamp; reported as HISTORICAL.",
            "WebSocket trade/depth are separate feed modules, not this REST snapshot.",
        ),
        observations=("spot_price_snapshot",),
        access_mode="official_public_rest",
        documentation_url="https://developers.binance.com/docs/binance-spot-api-docs/rest-api",
    )

    def provider_symbol(self, symbol: str) -> tuple[str, str] | None:
        return _BINANCE_SYMBOL_MAP.get(symbol.strip().upper())

    def _ticker_url(self, exchange_symbol: str) -> str:
        query = urllib.parse.urlencode({"symbol": exchange_symbol})
        return f"https://data-api.binance.vision/api/v3/ticker/price?{query}"

    def fetch_quote(
        self, *, symbol: str, name: str, asset_class: str = "spot_crypto",
        exchange: str = "BINANCE_SPOT", currency: str = "USDT",
        attested_sources: Iterable[str] = (), instrument_id: str | None = None,
    ) -> MarketQuote:
        retrieved_at = _utc_now()
        mapping = self.provider_symbol(symbol)
        if mapping is None:
            return self.unavailable(
                symbol=symbol, name=name, asset_class=asset_class, market_group="crypto",
                exchange=exchange, currency=currency,
                reason="symbol is not mapped to the approved Binance public spot watchlist",
                timestamp=retrieved_at, instrument_id=instrument_id,
            )
        exchange_symbol, quote_asset = mapping
        try:
            payload = self._get_json(self._ticker_url(exchange_symbol))
            if not isinstance(payload, dict):
                raise ProviderError("Binance price response was not an object")
            returned = str(payload.get("symbol") or "").strip().upper()
            if returned != exchange_symbol:
                raise ProviderError(
                    f"Binance symbol mismatch: expected {exchange_symbol}, received {returned or 'missing'}"
                )
            price = self._finite(payload.get("price"))
            if price is None or price <= 0:
                raise ProviderError("Binance price snapshot omitted price: value was not positive")
        except (ProviderError, ValueError, OverflowError, OSError, TypeError) as exc:
            return self.unavailable(
                symbol=symbol, name=name, asset_class=asset_class, market_group="crypto",
                exchange=exchange, currency=quote_asset,
                reason=str(exc), timestamp=retrieved_at, instrument_id=instrument_id,
            )
        # No exchange event timestamp exists on this REST price-only payload.
        # Retrieval time is not a market-event time and cannot justify LIVE.
        return self._quote(
            symbol=exchange_symbol, name=name, asset_class=asset_class,
            market_group="crypto", exchange="BINANCE_SPOT", currency=quote_asset,
            instrument_id=instrument_id, last=price,
            timestamp=retrieved_at, retrieved_at=retrieved_at,
            status=DataStatus.HISTORICAL,
            source=self.capability.name, quote_type="indicative",
            attested_sources=frozenset(attested_sources),
        )


# ---------------------------------------------------------------------------
# Commodities: deliberately disabled until an authorised provider is approved
# ---------------------------------------------------------------------------

class CommoditiesAdapter(_HttpAdapter):
    """Authenticated read-only commodity quote snapshots from SiftingIO.

    Only spot/reference symbols are mapped. MCX and expiry-specific futures
    remain unavailable until their exact contract identifiers are configured.
    """

    capability = ProviderCapability(
        name="siftingio-commodities",
        market_group="commodities",
        asset_classes=("commodities",),
        native_granularity="timestamped_top_of_book_snapshot",
        preferred_status=DataStatus.LIVE,
        requires_attestation=True,
        credentials_required=True,
        licensing_note=(
            "SiftingIO API data is accessed with a server-side key. Free-tier "
            "use is limited to internal, non-commercial projects; display and "
            "redistribution rights depend on the subscription terms."
        ),
        limitations=(
            "REST quote snapshots only; no MCX or expiry-specific futures mapping.",
            "WTI and Brent are reference series, not exchange-traded futures contracts.",
            "LIVE status requires explicit operator attestation and a fresh provider timestamp.",
        ),
        observations=("timestamped_top_of_book_quote",),
        access_mode="authenticated_official_rest",
        documentation_url="https://sifting.io/docs",
    )

    _SYMBOLS = {
        "XAUUSD": "XAUUSD",
        "XAGUSD": "XAGUSD",
        "WTI": "WTIUSD",
        "WTIUSD": "WTIUSD",
        "BRENT": "UKOUSD",
        "UKOUSD": "UKOUSD",
        "NATGAS": "NATGAS",
    }

    def _raw_get(self, url: str, *, accept: str) -> str:
        """Authenticated transport; the key is sent only as a request header."""
        api_key = os.environ.get("SIFTING_API_KEY", "").strip()
        if not api_key:
            raise ProviderError("SIFTING_API_KEY is not configured on the backend")
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": accept,
                "X-API-Key": api_key,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read(MAX_RESPONSE_BYTES)
        except urllib.error.HTTPError as exc:
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            detail = f"{self.capability.name} returned HTTP {exc.code}"
            if retry_after:
                detail += f" (Retry-After: {retry_after}s)"
            raise ProviderError(detail) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"{self.capability.name} request failed: {type(exc).__name__}") from exc
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProviderError(f"{self.capability.name} returned non-UTF-8 data") from exc

    def fetch_quote(
        self, *, symbol: str, name: str, asset_class: str = "commodities",
        exchange: str = "OTC", currency: str = "USD",
        attested_sources: Iterable[str] = (), instrument_id: str | None = None,
    ) -> MarketQuote:
        retrieved_at = _utc_now()
        requested_symbol = symbol.strip().upper()
        provider_symbol = self._SYMBOLS.get(requested_symbol)
        if provider_symbol is None:
            return self.unavailable(
                symbol=symbol, name=name, asset_class=asset_class,
                market_group="commodities", exchange=exchange, currency=currency,
                reason="no authorised SiftingIO mapping exists for this instrument; MCX and contract-month futures are not mapped",
                timestamp=retrieved_at, instrument_id=instrument_id,
            )
        api_key = os.environ.get("SIFTING_API_KEY", "").strip()
        if not api_key:
            return self.unavailable(
                symbol=symbol, name=name, asset_class=asset_class,
                market_group="commodities", exchange=exchange, currency=currency,
                reason="SIFTING_API_KEY is not configured on the backend",
                timestamp=retrieved_at, instrument_id=instrument_id,
            )
        url = (
            "https://api.sifting.io/v1/last/quote/commodities/"
            + urllib.parse.quote(provider_symbol, safe="")
        )
        try:
            payload = self._get_json(url)
            if not isinstance(payload, dict):
                raise ProviderError("commodity quote response was not an object")
            returned_symbol = str(payload.get("s") or "").strip().upper()
            normalized_returned_symbol = returned_symbol.replace("/", "").replace("_", "").replace("-", "")
            normalized_expected_symbol = provider_symbol.upper().replace("/", "").replace("_", "").replace("-", "")
            if normalized_returned_symbol != normalized_expected_symbol:
                raise ProviderError(
                    f"commodity quote symbol mismatch: expected {provider_symbol}, received {returned_symbol or 'missing'}"
                )
            bid = self._finite(payload.get("b"))
            ask = self._finite(payload.get("a"))
            stamp = self._finite(payload.get("t"))
            if bid is None or ask is None or bid <= 0 or ask <= 0:
                raise ProviderError("commodity quote omitted a positive bid or ask")
            if bid > ask:
                raise ProviderError("commodity quote returned a crossed market")
            if stamp is None or stamp <= 0:
                raise ProviderError("commodity quote omitted its event timestamp")
            observed_at = datetime.fromtimestamp(stamp / 1000.0, tz=timezone.utc)
            if observed_at > retrieved_at:
                raise ProviderError("commodity quote event timestamp is in the future")
            if (retrieved_at - observed_at).total_seconds() > 60:
                raise ProviderError("commodity quote is stale: event timestamp is older than 60 seconds")
        except (ProviderError, ValueError, OverflowError, OSError) as exc:
            return self.unavailable(
                symbol=symbol, name=name, asset_class=asset_class,
                market_group="commodities", exchange=exchange, currency=currency,
                reason=str(exc), timestamp=retrieved_at, instrument_id=instrument_id,
            )
        status = self.resolve_status(attested_sources, preferred=DataStatus.LIVE)
        return self._quote(
            symbol=symbol, name=name, asset_class=asset_class,
            market_group="commodities", exchange="SiftingIO reference",
            currency=currency, instrument_id=instrument_id,
            last=(bid + ask) / 2.0, bid=bid, ask=ask,
            timestamp=observed_at, retrieved_at=retrieved_at,
            status=status, source=self.capability.name, quote_type="mid",
            attested_sources=frozenset(attested_sources),
        )



# AllTick wire-protocol validation only. This parser is intentionally transport-
# independent: it consumes decoded JSON objects and does not open sockets,
# authorize quotes, or publish prices.
ALLTICK_GENERAL_MARKET_CODES = frozenset({
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "EURUSD", "USDJPY", "GBPUSD",
    "GOLD", "Silver", "UKOIL", "USOIL",
})
ALLTICK_STOCK_CODES = frozenset({"AAPL.US", "MSFT.US"})


def parse_alltick_tick(
    message: Any,
    *,
    expected_symbols: Iterable[str],
    retrieved_at: datetime | None = None,
    max_age_seconds: int = 60,
    max_future_skew_seconds: int = 5,
) -> dict[str, Any]:
    """Validate one AllTick server-pushed cmd_id=22998 tick.

    Official protocol directions: 22004 is the client subscription request,
    22005 its acknowledgement, and 22998 the server-pushed trade tick.
    This validator consumes decoded JSON only; it does not open sockets,
    authorize quotes, or publish prices.
    """
    if not isinstance(message, dict):
        raise ProviderError("AllTick message must be a JSON object")
    if message.get("cmd_id") != 22998:
        raise ProviderError("AllTick message is not a server tick update (cmd_id 22998)")
    data = message.get("data")
    if not isinstance(data, dict):
        raise ProviderError("AllTick tick omitted its data object")
    symbol = data.get("code")
    if not isinstance(symbol, str) or not symbol:
        raise ProviderError("AllTick tick omitted its instrument code")
    allowed = {item for item in expected_symbols if isinstance(item, str)}
    if symbol not in allowed:
        raise ProviderError("AllTick tick returned an unsubscribed instrument")
    raw_price = data.get("price")
    if isinstance(raw_price, bool) or not isinstance(raw_price, (int, float, str)):
        raise ProviderError("AllTick tick price must be a numeric value or numeric string")
    try:
        price = float(raw_price)
    except (TypeError, ValueError):
        raise ProviderError("AllTick tick price must be numeric") from None
    if not math.isfinite(price) or price <= 0:
        raise ProviderError("AllTick tick price must be finite and positive")
    raw_stamp = data.get("tick_time")
    if isinstance(raw_stamp, bool) or not isinstance(raw_stamp, int) or raw_stamp <= 0:
        raise ProviderError("AllTick tick_time must be a positive integer in milliseconds")
    now = retrieved_at or _utc_now()
    if not _aware_datetime(now):
        raise ProviderError("AllTick retrieval timestamp must be timezone-aware")
    try:
        event_at = datetime.fromtimestamp(raw_stamp / 1000.0, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        raise ProviderError("AllTick tick_time is outside the supported timestamp range") from None
    age = (now.astimezone(timezone.utc) - event_at).total_seconds()
    if age < -max_future_skew_seconds:
        raise ProviderError("AllTick tick timestamp is too far in the future")
    if age > max_age_seconds:
        raise ProviderError("AllTick tick is stale")
    return {
        "symbol": symbol,
        "last": price,
        "timestamp": event_at,
        "retrieved_at": now.astimezone(timezone.utc),
        "status": DataStatus.HISTORICAL,
        "source": "alltick-websocket",
    }


def _aware_datetime(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


class AllTickConnectionManager:
    """Not implemented: AllTick is intentionally unavailable pending licence review.

    This explicit fail-closed boundary prevents an unverified provider from
    entering the normalized quote registry. A future implementation must add
    a single backend-owned WebSocket lifecycle, protocol validation, heartbeat,
    reconnect pacing and deterministic mock tests before registration.
    """

    provider_name = "alltick-websocket"

    def __init__(self, *, enabled: bool = False) -> None:
        self.enabled = bool(enabled)

    def status(self) -> dict[str, Any]:
        from .data_licensing_gate import DataLicensingGate

        policy = DataLicensingGate().validate(self.provider_name)
        return {
            "provider": self.provider_name,
            "status": "disabled",
            "enabled": False,
            "connection_state": "not_started",
            "authorized": policy["authorized"],
            "reason": policy["reason"],
            "credential_configured": bool(os.getenv("ALLTICK_API_TOKEN")),
        }


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

ADAPTERS: dict[str, _HttpAdapter] = {
    "us": UsEquitiesAdapter(),
    "india": IndiaEquitiesAdapter(),
    "forex": EcbForexAdapter(),
    # Separate venue-specific and aggregated observations. The default crypto
    # board uses the Binance exchange snapshot; CoinGecko remains available as
    # a distinct optional adapter, not a replacement for exchange data.
    "crypto": BinanceCryptoAdapter(),
    "crypto_aggregated": CoinGeckoCryptoAdapter(),
    "commodities": CommoditiesAdapter(),
}


def adapters_for(market_group: str | None = None) -> list[_HttpAdapter]:
    if market_group is None:
        return [ADAPTERS[key] for key in ("us", "india", "forex", "crypto", "commodities")]
    normalized = market_group.strip().lower()
    if normalized == "crypto":
        # Exchange and aggregator are separate sources within the crypto group.
        return [ADAPTERS["crypto"], ADAPTERS["crypto_aggregated"]]
    adapter = ADAPTERS.get(normalized)
    if adapter is None:
        raise ValueError("market_group must be one of us, india, crypto, forex, commodities")
    return [adapter]


def adapter_manifest() -> dict[str, Any]:
    """Capability manifest for the terminal UI and the provider status endpoint."""
    return {
        "mode": "multi_market_normalized_adapters",
        "market_groups": ["us", "india", "forex", "crypto", "commodities"],
        "adapters": [ADAPTERS[key].capability.to_payload() for key in ("us", "india", "forex", "crypto", "crypto_aggregated", "commodities")],
        "credentials_required": any(item.capability.credentials_required for item in adapters_for()),
        "credentials_exposed": False,
        "live_claims_require_attestation": True,
        "note": (
            "SiftingIO commodities requires the server-side SIFTING_API_KEY. A source may only "
            "claim LIVE or DELAYED when the operator attests its exact adapter "
            "name; otherwise the same observation is labelled HISTORICAL. "
            "Failed fetches return UNAVAILABLE with a reason, never a price."
        ),
    }


def quotes_for_instruments(
    instruments: list[dict[str, Any]],
    *,
    attested_sources: Iterable[str] = (),
    max_workers: int = 4,
) -> list[MarketQuote]:
    """Fetch source-attributed quotes, keeping exchange and aggregation separate.

    Instruments can declare `provider` to select an exact adapter. Without
    it, the canonical market-group provider is used (Binance for crypto).
    """
    attested = tuple(attested_sources)
    import threading

    provider_locks: dict[str, threading.Lock] = {}

    def lock_for(name: str) -> threading.Lock:
        return provider_locks.setdefault(name, threading.Lock())

    def fetch_one(instrument: dict[str, Any]) -> MarketQuote:
        group = str(instrument.get("market_group") or "").strip().lower()
        requested_provider = str(instrument.get("provider") or "").strip().lower()
        if requested_provider:
            adapter = next(
                (candidate for candidate in adapters_for(group)
                 if candidate.capability.name == requested_provider),
                None,
            )
        else:
            adapter = ADAPTERS.get(group)
        symbol = str(instrument.get("symbol") or "").strip().upper()
        name = str(instrument.get("name") or symbol)
        asset_class = str(instrument.get("market") or "equity")
        exchange = str(instrument.get("venue") or "OTC")
        currency = str(instrument.get("currency") or "USD")
        instrument_id = instrument.get("instrument_id")
        if adapter is None:
            return unavailable_quote(
                symbol=symbol or "UNKNOWN", name=name or "Unknown instrument",
                asset_class=asset_class, market_group=group if group in MARKET_GROUPS else None,
                exchange=exchange, currency=currency,
                source="unrouted-market-group",
                reason=(f"requested provider {requested_provider!r} is not registered "
                        f"for market group {group!r}" if requested_provider
                        else f"no adapter is registered for market group {group!r}"),
                timestamp=_utc_now(), instrument_id=instrument_id,
            )
        try:
            with lock_for(adapter.capability.name):
                quote = adapter.fetch_quote(
                    symbol=symbol, name=name, asset_class=asset_class,
                    exchange=exchange, currency=currency,
                    attested_sources=attested, instrument_id=instrument_id,
                )
                from .provider_health import get_provider_health_registry
                get_provider_health_registry().record_observation(
                    quote.source,
                    status=quote.status,
                    retrieved_at=quote.retrieved_at,
                    error=(
                        quote.reason or "provider returned no usable observation"
                        if quote.status == DataStatus.UNAVAILABLE else ""
                    ),
                )
                return quote.model_copy(update={
                    "price_unit": instrument.get("price_unit"),
                    "benchmark": instrument.get("benchmark"),
                })
        except Exception as exc:  # noqa: BLE001 - isolate a single provider failure
            from .provider_health import get_provider_health_registry
            get_provider_health_registry().record_failure(
                adapter.capability.name,
                f"adapter error ({type(exc).__name__}); no price is implied",
            )
            return unavailable_quote(
                symbol=symbol or "UNKNOWN", name=name or "Unknown instrument",
                asset_class=asset_class, market_group=group if group in MARKET_GROUPS else None,
                exchange=exchange, currency=currency,
                source=adapter.capability.name,
                reason=f"adapter error ({type(exc).__name__}); no price is implied",
                timestamp=_utc_now(), instrument_id=instrument_id,
            )

    if not instruments:
        return []
    if len(instruments) == 1 or max_workers <= 1:
        return [fetch_one(item) for item in instruments]
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=min(max_workers, len(instruments))) as pool:
        return list(pool.map(fetch_one, instruments))
