"""Shared normalized historical-data interface for quant research.

Reuses the existing five-market historical pipeline (market_store.get_bars,
four_market_bars.interval_support and cached_terminal_snapshot). Historical
observations are never converted into LIVE status, never fabricated, and
never silently replaced with synthetic data.
"""
from __future__ import annotations

import math
import os
import re
from datetime import datetime, timezone
from typing import Any

import numpy as np

from ..four_market_bars import interval_support
from ..four_market_terminal import cached_terminal_snapshot
from ..instrument_master import search_instrument_master, sync_reference_catalogue
from ..market_store import get_bars
from .foundation import QuantResearchError, result_envelope

ALLOWED_INTERVAL_SECONDS = {"15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}
ALLOWED_HISTORICAL_STATUSES = {"HISTORICAL"}
ALLOWED_DELAYED_STATUSES = {"DELAYED"}
MAX_UNIVERSE_INSTRUMENTS = 25
MAX_HISTORY_LIMIT = 2000
MIN_UNIVERSE_OBSERVATIONS = 30
SYMBOL_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,31}$")
KNOWN_MARKET_GROUPS = ("us", "india", "forex", "crypto", "commodities")
MAX_DATASET_LIMIT = 5000
MAX_AGE_SECONDS_LIMIT = 315_576_000  # ~10 years


class QuantDataUnavailable(QuantResearchError):
    """Raised when verified observations are absent or fail provenance checks."""


def _parse_utc(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise QuantDataUnavailable("bar is missing an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise QuantDataUnavailable("bar has an invalid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise QuantDataUnavailable("bar timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _finite(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise QuantDataUnavailable(f"bar has invalid {name}") from exc
    if not math.isfinite(number):
        raise QuantDataUnavailable(f"bar has non-finite {name}")
    return number


def available_market_symbols(markets: list[str] | None = None) -> dict[str, Any]:
    """Discover verified symbols per market group from the five-market pipeline."""
    try:
        sync_reference_catalogue()
        catalogue = search_instrument_master(limit=200)["instruments"]
    except Exception as exc:  # noqa: BLE001 - surfaced, never silent
        raise QuantDataUnavailable(f"instrument master unavailable: {type(exc).__name__}") from exc
    snapshot = cached_terminal_snapshot(catalogue, market_groups=markets, ttl_seconds=15.0)
    groups: dict[str, list[dict[str, Any]]] = {}
    for group in snapshot.get("markets", []):
        key = group.get("market_group")
        if not key:
            continue
        rows = []
        for quote in group.get("quotes", []):
            symbol = quote.get("symbol")
            if not symbol or quote.get("status") == "UNAVAILABLE" or quote.get("last") is None:
                continue
            rows.append({
                "symbol": symbol,
                "status": str(quote.get("status", "HISTORICAL")).upper(),
                "source": quote.get("source"),
                "currency": quote.get("currency"),
                "intervals": sorted(interval_support(key).get("intervals", {}).keys()),
            })
        groups[key] = rows
    return {"market_groups": groups, "data_status": "verified_five_market_pipeline", "note": "Quote availability does not guarantee stored OHLCV history for every interval."}


def parse_dataset_query(
    spec: Any,
    *,
    default_symbol: str | None = None,
    default_limit: int = 500,
    default_min_observations: int = 20,
) -> dict[str, Any]:
    """Validate a single-dataset query spec for `load_verified_history`.

    Raises ValueError with a client-facing message for malformed types or
    out-of-bounds values so API routes can return HTTP 400 instead of 500.
    """
    if not isinstance(spec, dict):
        raise ValueError("dataset must be a mapping")
    symbol = str(spec.get("symbol") or default_symbol or "").strip()
    if not symbol or len(symbol) > 32:
        raise ValueError("dataset symbol must contain 1 to 32 characters")

    def _bounded_int(name: str, default: int) -> int:
        raw = spec.get(name, default)
        if isinstance(raw, bool):
            raise ValueError(f"dataset {name} must be an integer")
        if isinstance(raw, float) and not raw.is_integer():
            raise ValueError(f"dataset {name} must be an integer")
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ValueError(f"dataset {name} must be an integer") from None
        if not 2 <= value <= MAX_DATASET_LIMIT:
            raise ValueError(f"dataset {name} must be between 2 and {MAX_DATASET_LIMIT}")
        return value

    limit = _bounded_int("limit", default_limit)
    min_observations = _bounded_int("min_observations", default_min_observations)
    if min_observations > limit:
        raise ValueError("dataset min_observations must not exceed limit")
    interval = str(spec.get("interval") or "1d")
    if interval not in ALLOWED_INTERVAL_SECONDS:
        raise ValueError("unsupported interval")
    group = spec.get("market_group")
    if group is not None and str(group).strip().lower() not in KNOWN_MARKET_GROUPS:
        raise ValueError("invalid market_group")
    raw_age = spec.get("max_age_seconds")
    if raw_age is None:
        max_age = None
    else:
        if isinstance(raw_age, bool):
            raise ValueError("dataset max_age_seconds must be a number")
        try:
            max_age = float(raw_age)
        except (TypeError, ValueError):
            raise ValueError("dataset max_age_seconds must be a number") from None
        if not math.isfinite(max_age) or not 0 <= max_age <= MAX_AGE_SECONDS_LIMIT:
            raise ValueError(f"dataset max_age_seconds must be between 0 and {MAX_AGE_SECONDS_LIMIT}")
    return {
        "symbol": symbol,
        "interval": interval,
        "limit": limit,
        "min_observations": min_observations,
        "max_age_seconds": max_age,
        "market_group": str(group).strip().lower() if group else None,
        "allow_provider_fetch": bool(spec.get("allow_provider_fetch")),
    }


def normalize_instrument_spec(
    spec: Any,
    *,
    default_limit: int = 300,
) -> tuple[dict[str, Any], str | None]:
    """Validate one universe instrument spec without mutating caller data.

    Shared by capacity calibration and walk-forward scenario validation so both
    enforce identical identifier, market-group, interval and query-bound rules.
    """
    if not isinstance(spec, dict):
        return {}, "instrument spec must be a mapping"
    symbol = str(spec.get("symbol") or "").strip().upper()
    if not SYMBOL_PATTERN.match(symbol):
        return {"instrument": symbol or "UNKNOWN"}, "invalid instrument identifier"
    group = spec.get("market_group")
    if group is not None and str(group).strip().lower() not in KNOWN_MARKET_GROUPS:
        return {"instrument": symbol}, "invalid market_group"
    interval = str(spec.get("interval") or "1d")
    if interval not in ALLOWED_INTERVAL_SECONDS:
        return {"instrument": symbol}, "unsupported interval"
    try:
        limit = int(spec.get("limit") or default_limit)
    except (TypeError, ValueError):
        return {"instrument": symbol}, "invalid limit"
    if not MIN_UNIVERSE_OBSERVATIONS <= limit <= MAX_HISTORY_LIMIT:
        return {"instrument": symbol}, f"limit must be between {MIN_UNIVERSE_OBSERVATIONS} and {MAX_HISTORY_LIMIT}"
    return {
        "symbol": symbol,
        "market_group": str(group).strip().lower() if group else None,
        "interval": interval,
        "limit": limit,
        "source": spec.get("source"),
        "currency": spec.get("currency"),
        "catalog_status": spec.get("catalog_status"),
        "allow_provider_fetch": bool(spec.get("allow_provider_fetch")),
    }, None


def discover_instrument_universe(
    market_groups: list[str] | None = None,
    *,
    max_symbols: int = MAX_UNIVERSE_INSTRUMENTS,
    limit: int = 300,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Resolve the instrument universe from the instrument-master/provider catalog.

    Returns independent specs and discovery diagnostics. Deduplicates by market
    and symbol without substituting another instrument or provider.
    """
    if isinstance(max_symbols, bool) or not isinstance(max_symbols, int) or not 1 <= max_symbols <= MAX_UNIVERSE_INSTRUMENTS:
        raise QuantDataUnavailable(f"max_symbols must be between 1 and {MAX_UNIVERSE_INSTRUMENTS}")
    catalog = available_market_symbols(market_groups)
    specs: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    seen_symbols: set[str] = set()
    by_market: dict[str, int] = {}
    duplicates, invalid = [], []
    total_discovered = 0
    for group, rows in (catalog.get("market_groups") or {}).items():
        for row in rows:
            total_discovered += 1
            symbol = str(row.get("symbol") or "").strip().upper()
            key = (group, symbol)
            if not SYMBOL_PATTERN.match(symbol):
                invalid.append({"instrument": symbol or "UNKNOWN", "market_group": group,
                                "reason": "invalid instrument identifier"})
                continue
            if key in seen_keys or symbol in seen_symbols:
                duplicates.append({"instrument": symbol, "market_group": group,
                                   "reason": "duplicate instrument in discovered universe"})
                continue
            seen_keys.add(key)
            seen_symbols.add(symbol)
            by_market[group] = by_market.get(group, 0) + 1
            if len(specs) < max_symbols:
                specs.append({
                    "symbol": symbol, "market_group": group, "interval": "1d",
                    "limit": limit, "source": row.get("source"), "currency": row.get("currency"),
                    "catalog_status": row.get("status"),
                })
    return specs, {
        "total_discovered": total_discovered,
        "unique_discovered": len(seen_keys),
        "duplicate_discovered": duplicates,
        "invalid_discovered": invalid,
        "by_market": by_market,
        "selected": len(specs),
        "truncated_by_max_symbols": total_discovered - len(duplicates) - len(invalid) - len(specs),
        "data_status": catalog.get("data_status"),
        "note": catalog.get("note"),
    }


def normalize_historical_bars(
    payload: dict[str, Any],
    *,
    symbol: str,
    interval: str,
    min_observations: int = 20,
    expected_currency: str | None = None,
    expected_units: str | None = None,
    max_age_seconds: float | None = None,
    attested_sources: tuple[str, ...] = (),
    now: datetime | None = None,
) -> dict[str, Any]:
    """Validate and normalize stored OHLCV bars into quant-ready series."""
    if interval not in ALLOWED_INTERVAL_SECONDS:
        raise QuantDataUnavailable("unsupported interval")
    if isinstance(min_observations, bool) or not isinstance(min_observations, int) or not 2 <= min_observations <= 5000:
        raise QuantDataUnavailable("min_observations must be between 2 and 5000")
    if max_age_seconds is not None and (not isinstance(max_age_seconds, (int, float)) or max_age_seconds <= 0):
        raise QuantDataUnavailable("max_age_seconds must be positive")
    rows = payload.get("bars") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise QuantDataUnavailable("no verified bars available from provider")

    step = ALLOWED_INTERVAL_SECONDS[interval]
    reference_now = now or datetime.now(timezone.utc)
    by_timestamp: dict[str, dict[str, Any]] = {}
    duplicate_source_keys = 0
    multi_source_timestamps = 0
    status_labels: set[str] = set()
    sources: set[str] = set()
    currencies: set[str] = set()
    units: set[str] = set()
    parsed_rows: list[dict[str, Any]] = []

    for row in rows:
        if not isinstance(row, dict):
            raise QuantDataUnavailable("bar row is not an object")
        ts = _parse_utc(row.get("timestamp"))
        if not row.get("retrieved_at"):
            raise QuantDataUnavailable("bar is missing retrieval timestamp")
        retrieved = _parse_utc(row.get("retrieved_at"))
        status = str(row.get("status") or "").upper()
        if status not in ALLOWED_HISTORICAL_STATUSES and status not in ALLOWED_DELAYED_STATUSES:
            raise QuantDataUnavailable(f"unverified bar status {status or 'MISSING'}; refusing to convert to HISTORICAL")
        if status in ALLOWED_DELAYED_STATUSES and str(row.get("source")) not in attested_sources:
            raise QuantDataUnavailable("DELAYED status requires operator attestation of its source")
        source = str(row.get("source") or "").strip()
        if not source:
            raise QuantDataUnavailable("bar is missing provider source")
        open_ = _finite(row.get("open"), "open")
        high = _finite(row.get("high"), "high")
        low = _finite(row.get("low"), "low")
        close = _finite(row.get("close"), "close")
        volume = _finite(row.get("volume", 0.0), "volume")
        if min(open_, high, low, close) <= 0 or high < max(open_, low, close) or low > min(open_, high, close) or volume < 0:
            raise QuantDataUnavailable("bar failed OHLCV coherence check")
        if retrieved is not None and retrieved < ts:
            raise QuantDataUnavailable("retrieval timestamp precedes event timestamp")
        key = ts.isoformat().replace("+00:00", "Z")
        if (key, source) in {(r["timestamp"], r["source"]) for r in parsed_rows}:
            duplicate_source_keys += 1
            continue
        currency = str(row.get("currency") or "").upper()
        unit = str(row.get("unit") or "").strip()
        if currency:
            currencies.add(currency)
        if unit:
            units.add(unit)
        status_labels.add(status)
        sources.add(source)
        parsed_rows.append({
            "timestamp": key, "epoch": ts.timestamp(), "open": open_, "high": high,
            "low": low, "close": close, "volume": volume, "source": source,
            "status": status, "retrieved_at": retrieved.isoformat() if retrieved else None,
            "currency": currency or None, "unit": unit or None,
            "provider_symbol": str(row.get("provider_symbol") or "").strip() or None,
        })

    if duplicate_source_keys:
        raise QuantDataUnavailable("duplicate observations for the same timestamp and provider source")

    for item in parsed_rows:
        if item["timestamp"] not in by_timestamp:
            by_timestamp[item["timestamp"]] = item
        else:
            multi_source_timestamps += 1
    # Deterministic canonical source selection: lexicographically smallest source.
    canonical = [by_timestamp[k] for k in sorted(by_timestamp, key=lambda k: (by_timestamp[k]["epoch"], by_timestamp[k]["source"]))]
    # Ensure only one observation per canonical timestamp, choosing preferred source.
    dedup: dict[str, dict[str, Any]] = {}
    for item in canonical:
        prev = dedup.get(item["timestamp"])
        if prev is None or item["source"] < prev["source"]:
            dedup[item["timestamp"]] = item
    series = [dedup[k] for k in sorted(dedup, key=lambda k: dedup[k]["epoch"])]

    if len(series) < min_observations:
        raise QuantDataUnavailable(f"insufficient verified observations: {len(series)} < {min_observations}")
    epoch_steps = [series[i]["epoch"] - series[i - 1]["epoch"] for i in range(1, len(series))]
    if any(delta <= 0 for delta in epoch_steps):
        raise QuantDataUnavailable("non-increasing timestamps")
    missing_candles = sum(max(0, int(round(delta / step)) - 1) for delta in epoch_steps)
    irregular_intervals = sum(1 for delta in epoch_steps if abs(delta / step - round(delta / step)) > 0.01)
    latest_event = _parse_utc(series[-1]["timestamp"])
    if max_age_seconds is not None and (reference_now - latest_event).total_seconds() > max_age_seconds:
        raise QuantDataUnavailable("latest observation is stale for the requested max_age_seconds")

    if expected_currency and currencies and expected_currency.upper() not in currencies:
        raise QuantDataUnavailable("currency mismatch with requested instrument")
    if expected_units and units and expected_units not in units:
        raise QuantDataUnavailable("unit mismatch with requested instrument")
    if len(currencies) > 1 or len(units) > 1:
        raise QuantDataUnavailable("mixed currencies or units in the selected dataset")

    closes = np.asarray([item["close"] for item in series], dtype=float)
    simple_returns = np.diff(closes) / closes[:-1]
    log_returns = np.diff(np.log(closes))
    return result_envelope("verified_historical_dataset", {
        "symbol": symbol.upper(),
        "interval": interval,
        "count": len(series),
        "bars": series,
        "timestamps": [item["timestamp"] for item in series],
        "closes": closes.tolist(),
        "returns": simple_returns.tolist(),
        "log_returns": log_returns.tolist(),
        "spread": closes.tolist(),
        "observation_period": {"start": series[0]["timestamp"], "end": series[-1]["timestamp"]},
        "retrieval_timestamp": max((item["retrieved_at"] for item in series if item["retrieved_at"]), default=None),
        "provenance": {
            "sources": sorted(sources),
            "statuses": sorted(status_labels),
            "currency": sorted(currencies)[0] if len(currencies) == 1 else None,
            "units": sorted(units)[0] if len(units) == 1 else None,
            "provider_source": sorted(sources)[0] if len(sources) == 1 else "mixed",
            "provider_symbols": sorted({item["provider_symbol"] for item in series if item.get("provider_symbol")}),
            "status": "HISTORICAL" if status_labels <= ALLOWED_HISTORICAL_STATUSES else "ATTESTED_DELAYED",
            "contract_metadata": (
                _COMMODITY_CONTRACT_META[sorted({item["provider_symbol"] for item in series if item.get("provider_symbol")})[0]]
                if sorted(sources) == ["yahoo-commodity-futures"]
                and len({item["provider_symbol"] for item in series if item.get("provider_symbol")}) == 1
                and sorted({item["provider_symbol"] for item in series if item.get("provider_symbol")})[0] in _COMMODITY_CONTRACT_META
                else None
            ),
        },
        "diagnostics": {
            "missing_candles": missing_candles,
            "irregular_intervals": irregular_intervals,
            "multi_source_timestamps": multi_source_timestamps,
            "duplicate_source_keys": duplicate_source_keys,
            "duplicate_observations": len(parsed_rows) - len(by_timestamp),
            "span_seconds": series[-1]["epoch"] - series[0]["epoch"],
            "ohlc_consistent": True,
        },
        "data_classification": "HISTORICAL_VERIFIED_PROVIDER",
        "limitations": [
            "Stored observations only; absence of bars is not zero volume or a flat price.",
            "HISTORICAL labels are never promoted to LIVE or DELAYED without explicit attestation.",
        ],
    }, inputs={"symbol": symbol.upper(), "interval": interval, "min_observations": min_observations, "max_age_seconds": max_age_seconds})


_GROUP_CURRENCY_UNITS = {
    "us": ("USD", "USD per share"),
    "india": ("INR", "INR per share"),
    "crypto": ("USDT", "USDT per unit"),
    # Futures continuous-contract prices from the reverse-engineered Yahoo
    # chart v8 endpoint; NOT EIA daily spot or MCX contract-month futures.
    "commodities": ("USD", "USD per futures contract unit"),
    # ECB fixings are published as <quote> per 1 EUR; the provider batch does
    # not declare a single currency/unit field, so we never invent one.
    "forex": (None, None),
}

_COMMODITY_FUTURES_MAP = {
    "WTI": "CL=F", "CL=F": "CL=F", "WTIUSD": "CL=F",
    "BRENT": "BZ=F", "BZ=F": "BZ=F", "UKOUSD": "BZ=F",
    "GOLD": "GC=F", "GC=F": "GC=F", "XAUUSD": "GC=F",
    "SILVER": "SI=F", "SI=F": "SI=F", "XAGUSD": "SI=F",
    "NATGAS": "NG=F", "NG=F": "NG=F",
}

# Contract multipliers are published CME/ICE specifications; the provider does
# not return them in the chart payload, so they are documented metadata only
# (never used to fabricate volume, turnover or notional liquidity).
_COMMODITY_CONTRACT_META: dict[str, dict[str, Any]] = {
    "CL=F": {"contract_name": "WTI Crude Oil futures (continuous front month)",
             "contract_multiplier": 1000, "multiplier_unit": "barrels per contract",
             "volume_unit": "contracts", "multiplier_source": "CME published contract specification"},
    "BZ=F": {"contract_name": "Brent Crude futures (continuous front month)",
             "contract_multiplier": 1000, "multiplier_unit": "barrels per contract",
             "volume_unit": "contracts", "multiplier_source": "ICE published contract specification"},
    "GC=F": {"contract_name": "Gold futures (continuous front month)",
             "contract_multiplier": 100, "multiplier_unit": "troy ounces per contract",
             "volume_unit": "contracts", "multiplier_source": "CME published contract specification"},
    "SI=F": {"contract_name": "Silver futures (continuous front month)",
             "contract_multiplier": 5000, "multiplier_unit": "troy ounces per contract",
             "volume_unit": "contracts", "multiplier_source": "CME published contract specification"},
    "NG=F": {"contract_name": "Natural Gas futures (continuous front month)",
             "contract_multiplier": 10000, "multiplier_unit": "MMBtu per contract",
             "volume_unit": "contracts", "multiplier_source": "CME published contract specification"},
}


def _yahoo_commodity_bars(symbol: str, interval: str, limit: int):
    """Read-only commodity futures OHLCV via the reverse-engineered Yahoo chart v8 endpoint.

    Only explicitly mapped continuous futures contracts are resolved. EIA daily
    spot quotations are never converted into OHLCV, and MCX/contract-month
    futures remain unavailable without a verified mapping.
    """
    from ..market_data import DataStatus, MarketDataBatch
    from ..yahoo_finance_adapter import YahooFinanceAdapter

    normalized = symbol.strip().upper()
    provider_symbol = _COMMODITY_FUTURES_MAP.get(normalized)
    if provider_symbol is None:
        raise QuantDataUnavailable(
            f"no verified commodity futures OHLCV mapping for {normalized}; EIA spot and MCX contracts remain unavailable"
        )
    batch = YahooFinanceAdapter().get_bars_sync(provider_symbol, interval, limit)
    meta = _COMMODITY_CONTRACT_META[provider_symbol]
    return MarketDataBatch(
        symbol=normalized, interval=interval, status=DataStatus.HISTORICAL,
        source="yahoo-commodity-futures", provider_symbol=provider_symbol,
        retrieved_at=batch.retrieved_at, bars=batch.bars,
        warnings=batch.warnings + [
            f"Mapped to continuous futures contract {provider_symbol} ({meta['contract_name']}); "
            "not EIA daily spot or MCX contract-month futures.",
            f"Provider volume is in {meta['volume_unit']}; documented multiplier "
            f"{meta['contract_multiplier']} {meta['multiplier_unit']} is metadata only, "
            "not executable liquidity or notional turnover.",
            "Unofficial public Yahoo chart endpoint; research only, no redistribution claim.",
        ],
    )


def fetch_provider_history(
    *,
    market_group: str,
    symbol: str,
    interval: str = "1d",
    limit: int = 500,
) -> dict[str, Any]:
    """Read-only fetch from the existing five-market provider fetchers.

    This does NOT call ingest_bars() or write to any database. It converts the
    provider's MarketDataBatch into the same shape as market_store.get_bars so
    normalize_historical_bars() applies identical provenance validation.
    """
    from .. import four_market_bars
    group = str(market_group or "").strip().lower()
    if group not in _GROUP_CURRENCY_UNITS:
        raise QuantDataUnavailable("market_group must be one of us, india, forex, crypto, commodities")
    if interval not in ALLOWED_INTERVAL_SECONDS:
        raise QuantDataUnavailable("unsupported interval")
    if not isinstance(symbol, str) or not symbol.strip() or len(symbol) > 32:
        raise QuantDataUnavailable("symbol must contain 1 to 32 characters")
    if not isinstance(limit, bool) and isinstance(limit, int) and not 1 <= limit <= 5000:
        raise QuantDataUnavailable("limit must be between 1 and 5000")
    try:
        if group in ("us", "india"):
            batch = four_market_bars._yahoo_bars(symbol, interval, group, "", limit)
        elif group == "commodities":
            batch = _yahoo_commodity_bars(symbol, interval, limit)
        elif group == "forex":
            batch = four_market_bars._ecb_bars(symbol, interval, limit)
        else:
            try:
                batch = four_market_bars._coingecko_bars(symbol, interval, limit)
            except Exception:  # noqa: BLE001 - documented read-only Binance backup
                from ..public_data_backups import binance_klines_bars
                batch = binance_klines_bars(symbol, interval, limit)
    except Exception as exc:  # noqa: BLE001 - surface as explicit unavailable
        raise QuantDataUnavailable(f"provider fetch failed ({type(exc).__name__})") from None
    currency, units = _GROUP_CURRENCY_UNITS[group]
    retrieved = batch.retrieved_at.isoformat()
    rows = [{
        "timestamp": bar.timestamp.isoformat().replace("+00:00", "Z"),
        "retrieved_at": retrieved,
        "open": bar.open, "high": bar.high, "low": bar.low,
        "close": bar.close, "volume": bar.volume,
        "status": batch.status.value.upper(), "source": batch.source,
        "currency": currency, "unit": units, "provider_symbol": batch.provider_symbol or batch.symbol,
    } for bar in batch.bars]
    return {"symbol": batch.symbol, "interval": batch.interval, "count": len(rows), "bars": rows}


def load_verified_history(
    *,
    symbol: str,
    interval: str = "1d",
    limit: int = 500,
    min_observations: int = 20,
    max_age_seconds: float | None = None,
    expected_currency: str | None = None,
    expected_units: str | None = None,
    market_group: str | None = None,
    allow_provider_fetch: bool = False,
) -> dict[str, Any]:
    """Load stored five-market bars and validate them for quantitative research.

    Optionally, with explicit `allow_provider_fetch=True`, falls back to a
    read-only provider fetch (never a database write or synthetic substitute).
    """
    if not isinstance(symbol, str) or not symbol.strip() or len(symbol) > 32:
        raise QuantDataUnavailable("symbol must contain 1 to 32 characters")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 2 <= limit <= 5000:
        raise QuantDataUnavailable("limit must be between 2 and 5000")
    from ..env_validation import attested_data_sources
    try:
        raw = get_bars(symbol.strip().upper(), interval, limit)
    except Exception as exc:  # noqa: BLE001 - provider/storage failure surfaces as unavailable
        raise QuantDataUnavailable(f"historical provider unavailable ({type(exc).__name__})") from None
    attested = tuple(attested_data_sources())
    try:
        return normalize_historical_bars(
            raw, symbol=symbol, interval=interval, min_observations=min_observations,
            expected_currency=expected_currency, expected_units=expected_units,
            max_age_seconds=max_age_seconds, attested_sources=attested,
        )
    except QuantDataUnavailable as stored_error:
        if not allow_provider_fetch or not market_group:
            raise
        fetched = fetch_provider_history(
            market_group=market_group, symbol=symbol, interval=interval, limit=limit,
        )
        result = normalize_historical_bars(
            fetched, symbol=symbol, interval=interval, min_observations=min_observations,
            expected_currency=expected_currency, expected_units=expected_units,
            max_age_seconds=max_age_seconds, attested_sources=attested,
        )
        result["data_origin"] = "read_only_provider_fetch_no_db_write"
        result["stored_dataset_error"] = str(stored_error)
        return result
