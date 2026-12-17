"""
TejHQ historical EOD pipeline for NSE equities, with NSE bhavcopy fallback.

TejHQ (https://api.tejhq.dev) serves exchange-published daily bhavcopy as a
keyless OHLCV endpoint (``/v1/ohlcv/nse/{symbol}``) with optional bearer auth
for adjusted/delivery/symbol-history endpoints. Corporate actions are also
keyless (``/v1/actions/{symbol}``).

Design rules (repo honesty invariant):

* No fabricated rows. A failed, truncated or unparsable fetch returns an
  explicit ``unavailable`` result; it never returns zeros, a cached guess or
  synthetic prices.
* Missing dates are reported, never filled. Calendar gaps include exchange
  holidays and cannot be distinguished from outages, so the report carries a
  ``sessions_unknown`` flag and the data is still labelled HISTORICAL.
* Duplicates within a source are collapsed and counted; cross-source overlap
  is allowed because market_bars is keyed by (symbol, interval, timestamp,
  source).
* Provenance is explicit: source name, provider symbol, retrieved_at, and the
  validation report travel with every batch.
* Corporate actions are returned separately. Stored prices are RAW (not
  adjusted), so a backtest must apply actions or use /v1/adjusted with a key;
  the report says ``prices_adjusted: false`` so nobody assumes otherwise.
"""
from __future__ import annotations

import csv
import io
import json
import time
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .market_data import DataStatus, MarketDataBatch, OHLCVBar
from .postgres_market_store import store_batch

TEJHQ_BASE_URL = "https://api.tejhq.dev"
TEJHQ_USER_AGENT = "MARKET-MIND-AI research/1.0 (+historical EOD, research-only)"
HTTP_TIMEOUT_SECONDS = 15
MAX_RETRIES = 2
MAX_PAGES = 50
PAGE_ROWS_CAP = 5000
CACHE_TTL_SECONDS = 600
MAX_FALLBACK_DAYS = 250
MAX_FALLBACK_ATTEMPTS = 400
NSE_BHAVCOPY_TEMPLATE = (
    "https://nsearchives.nseindia.com/content/cm/"
    "BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"
)

_CACHE: dict[tuple[str, str, str], tuple[float, list[dict[str, Any]]]] = {}


class TejHQError(RuntimeError):
    """Provider transport/parse failure; never includes a bearer token."""


@dataclass(frozen=True)
class HistoryBar:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    turnover: float | None = None
    trades: int | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _get_json(
    url: str,
    *,
    api_key: str | None = None,
    timeout: float = HTTP_TIMEOUT_SECONDS,
    retries: int = MAX_RETRIES,
) -> Any:
    """GET JSON with bounded exponential-backoff retries; no secrets in errors."""
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        request = Request(url, headers={"User-Agent": TEJHQ_USER_AGENT, "Accept": "application/json"})
        if api_key:
            request.add_header("Authorization", f"Bearer {api_key}")
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            last_error = error
            if error.code in {400, 401, 403, 404} or attempt >= retries:
                break
        except (URLError, TimeoutError, json.JSONDecodeError, OSError) as error:
            last_error = error
        if attempt < retries:
            time.sleep(0.5 * (2**attempt))
    raise TejHQError(f"tejhq request failed after {retries + 1} attempts: {type(last_error).__name__}")


def _parse_date(value: str) -> date:
    return date.fromisoformat(value[:10])


def _row_to_bar(row: dict[str, Any]) -> HistoryBar | None:
    try:
        close = float(row["close"])
        open_price = float(row["open"])
        high = float(row["high"])
        low = float(row["low"])
        volume = float(row.get("volume") or 0)
    except (KeyError, TypeError, ValueError):
        return None
    if not all(map(lambda value: value == value and abs(value) != float("inf"), (open_price, high, low, close, volume))):
        return None
    return HistoryBar(
        date=str(row["date"])[:10],
        open=open_price,
        high=high,
        low=low,
        close=close,
        volume=volume,
        turnover=float(row["turnover"]) if row.get("turnover") is not None else None,
        trades=int(row["trades"]) if row.get("trades") is not None else None,
    )


def fetch_tejhq_ohlcv(
    symbol: str,
    start: date,
    end: date,
    *,
    exchange: str = "nse",
    api_key: str | None = None,
    use_cache: bool = True,
) -> list[HistoryBar]:
    """Fetch a date range with automatic continuation when the API caps pages.

    The API returns everything for a range today; the loop still handles a
    capped response by continuing from the last returned date, up to
    MAX_PAGES, and never invents rows for the gap.
    """
    key = (symbol.upper(), exchange, start.isoformat(), end.isoformat())
    if use_cache and key in _CACHE:
        cached_at, cached = _CACHE[key]
        if time.time() - cached_at < CACHE_TTL_SECONDS:
            return cached

    rows: list[HistoryBar] = []
    cursor = start
    pages = 0
    while pages < MAX_PAGES:
        pages += 1
        params = urlencode({"from": cursor.isoformat(), "to": end.isoformat()})
        url = f"{TEJHQ_BASE_URL}/v1/ohlcv/{exchange}/{symbol.upper()}?{params}"
        payload = _get_json(url, api_key=api_key)
        batch = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(batch, list):
            raise TejHQError("unexpected response shape (missing data array)")
        parsed = [bar for bar in (_row_to_bar(row) for row in batch) if bar is not None]
        rows.extend(parsed)
        if len(parsed) < PAGE_ROWS_CAP:
            break
        last = parsed[-1].date if parsed else None
        if last is None or last >= end.isoformat():
            break
        cursor = _parse_date(last) + timedelta(days=1)
    else:
        raise TejHQError("tejhq pagination limit reached without a complete page")

    if use_cache:
        _CACHE[key] = (time.time(), rows)
    return rows


def fetch_corporate_actions(symbol: str, *, api_key: str | None = None) -> tuple[list[dict[str, Any]], str | None]:
    """Return raw corporate actions (keyless) or ( [], reason )."""
    try:
        payload = _get_json(f"{TEJHQ_BASE_URL}/v1/actions/{symbol.upper()}", api_key=api_key)
    except TejHQError as error:
        return [], str(error)
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return [], "unexpected response shape"
    return data, None


def validate_history_bars(
    bars: Sequence[HistoryBar],
    *,
    expected_start: date,
    expected_end: date,
    actions: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    """Structural + range validation. Reports gaps; never fills or invents rows."""
    ordered = sorted(bars, key=lambda bar: bar.date)
    seen: dict[str, HistoryBar] = {}
    duplicates = 0
    for bar in ordered:
        if bar.date in seen:
            duplicates += 1
        seen[bar.date] = bar
    unique = list(seen.values())

    ohlcv_issues: list[dict[str, Any]] = []
    volume_issues: list[dict[str, Any]] = []
    for bar in unique:
        if bar.high < bar.low:
            ohlcv_issues.append({"date": bar.date, "issue": "high_below_low"})
        if not (bar.low <= bar.close <= bar.high):
            ohlcv_issues.append({"date": bar.date, "issue": "close_outside_range"})
        if bar.open <= 0 or bar.high <= 0 or bar.low <= 0 or bar.close <= 0:
            ohlcv_issues.append({"date": bar.date, "issue": "non_positive_price"})
        if bar.volume < 0:
            volume_issues.append({"date": bar.date, "volume": bar.volume})

    start = _parse_date(unique[0].date) if unique else expected_start
    end = _parse_date(unique[-1].date) if unique else expected_end
    calendar_days = (end - start).days + 1
    present = {bar.date for bar in unique}
    missing = [
        (start + timedelta(days=offset)).isoformat()
        for offset in range(calendar_days)
        if (start + timedelta(days=offset)).isoformat() not in present
    ]

    warnings: list[str] = []
    if actions:
        warnings.append(f"{len(actions)} corporate action(s) on record; stored prices are raw and unadjusted")
    if duplicates:
        warnings.append(f"{duplicates} duplicate date(s) collapsed within source")
    if missing:
        warnings.append(f"{len(missing)} calendar day(s) absent (holidays and/or gaps cannot be distinguished)")

    return {
        "valid": not ohlcv_issues and not volume_issues,
        "result": "valid" if not ohlcv_issues and not volume_issues else "invalid",
        "bar_count": len(unique),
        "first_date": unique[0].date if unique else None,
        "last_date": unique[-1].date if unique else None,
        "requested_start": expected_start.isoformat(),
        "requested_end": expected_end.isoformat(),
        "duplicate_dates_removed": duplicates,
        "missing_calendar_dates_count": len(missing),
        "missing_calendar_dates_sample": missing[:10],
        "ohlcv_issues": ohlcv_issues[:20],
        "ohlcv_issue_count": len(ohlcv_issues),
        "volume_issues": volume_issues[:20],
        "volume_issue_count": len(volume_issues),
        "corporate_actions_count": len(actions),
        "prices_adjusted": False,
        "sessions_unknown": True,
        "warnings": warnings,
        "limitations": [
            "Calendar gaps include NSE holidays; the source does not publish a session calendar here.",
            "Prices are raw bhavcopy prices, not split/dividend adjusted.",
            "Corporate actions are reported separately and are not applied to bars.",
        ],
    }


def _to_market_batch(
    symbol: str,
    bars: Sequence[HistoryBar],
    *,
    source: str,
    retrieved_at: datetime,
    warnings: list[str],
) -> MarketDataBatch:
    ohlcv = [
        OHLCVBar(
            timestamp=datetime.fromisoformat(bar.date).replace(tzinfo=timezone.utc),
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            volume=bar.volume,
        )
        for bar in sorted(bars, key=lambda item: item.date)
    ]
    return MarketDataBatch(
        symbol=symbol.upper(),
        interval="1d",
        status=DataStatus.HISTORICAL,
        source=source,
        provider_symbol=symbol.upper(),
        retrieved_at=retrieved_at,
        bars=ohlcv[:5000],
        warnings=warnings,
    )


def store_history_bars(
    symbol: str,
    bars: Sequence[HistoryBar],
    *,
    source: str,
    retrieved_at: datetime | None = None,
    warnings: list[str] | None = None,
    connect: Any = None,
) -> dict[str, Any]:
    """Persist a validated batch through the existing market_bars schema."""
    if not bars:
        return {"stored": 0, "storage": "unavailable", "detail": "no bars to store"}
    retrieved = retrieved_at or _utc_now()
    batch = _to_market_batch(
        symbol, bars, source=source, retrieved_at=retrieved, warnings=warnings or []
    )
    try:
        stored = store_batch(batch, connect=connect)
    except RuntimeError as error:
        return {"stored": 0, "storage": "unavailable", "detail": str(error)}
    return {
        "stored": stored.get("stored", 0),
        "storage": "postgres",
        "detail": stored.get("data_note"),
        "first_timestamp": stored.get("first_timestamp"),
        "last_timestamp": stored.get("last_timestamp"),
        "source": batch.source,
        "status": batch.status.value,
    }


def _fetch_bhavcopy_day(day: date, *, symbol: str, timeout: float = 10.0) -> list[HistoryBar]:
    url = NSE_BHAVCOPY_TEMPLATE.format(ymd=day.strftime("%Y%m%d"))
    request = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 MARKET-MIND-AI research/1.0",
            "Accept": "application/zip,text/csv,*/*",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = response.read()
    except (HTTPError, URLError, TimeoutError, OSError) as error:
        raise TejHQError(f"bhavcopy {day.isoformat()} failed: {type(error).__name__}") from error
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile as error:
        raise TejHQError(f"bhavcopy {day.isoformat()} is not a zip") from error
    entry = next((item for item in archive.namelist() if item.lower().endswith(".csv")), None)
    if entry is None:
        raise TejHQError(f"bhavcopy {day.isoformat()} has no CSV")
    text = archive.read(entry).decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    bars: list[HistoryBar] = []
    for row in reader:
        if (row.get("TckrSymb") or "").strip().upper() != symbol.upper():
            continue
        if (row.get("SctySrs") or "EQ").strip().upper() not in {"EQ", "BE"}:
            continue
        try:
            bars.append(
                HistoryBar(
                    date=(row.get("TradDt") or "").strip(),
                    open=float(row["OpnPric"]),
                    high=float(row["HghPric"]),
                    low=float(row["LwPric"]),
                    close=float(row["ClsPric"]),
                    volume=float(row.get("TtlTradgVol") or 0),
                    turnover=float(row["TtlTrfVal"]) if row.get("TtlTrfVal") else None,
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return bars


def fetch_bhavcopy_history(
    symbol: str,
    start: date,
    end: date,
    *,
    max_attempts: int = MAX_FALLBACK_ATTEMPTS,
) -> list[HistoryBar]:
    """Walk calendar days backward from ``end`` and collect available bhavcopy rows.

    Missing days are simply skipped (no data file or no matching row); the
    caller reports the resulting gaps. Never invents a bar for a missing day.
    """
    bars: list[HistoryBar] = []
    day = end
    attempts = 0
    while day >= start and attempts < max_attempts and len(bars) < PAGE_ROWS_CAP:
        attempts += 1
        try:
            bars.extend(_fetch_bhavcopy_day(day, symbol=symbol))
        except TejHQError:
            pass
        day -= timedelta(days=1)
    return bars


def fetch_history(
    symbols: Sequence[str],
    start: date,
    end: date,
    *,
    api_key: str | None = None,
    allow_bhavcopy_fallback: bool = True,
    connect: Any = None,
    include_bars: bool = False,
    max_bars: int = 300,
) -> dict[str, Any]:
    """Fetch, validate and store NSE history for one or more symbols.

    Returns per-symbol results plus an aggregate. Primary source is TejHQ;
    NSE bhavcopy is the independent fallback when TejHQ fails or returns no
    rows for a symbol. Both paths are stored with explicit source labels.
    """
    retrieved_at = _utc_now()
    results: list[dict[str, Any]] = []
    for raw_symbol in symbols:
        symbol = raw_symbol.strip().upper()
        if not symbol:
            continue
        primary_error: str | None = None
        bars: list[HistoryBar] = []
        source = "tejhq"
        try:
            bars = fetch_tejhq_ohlcv(symbol, start, end, api_key=api_key)
        except TejHQError as error:
            primary_error = str(error)
        if not bars and allow_bhavcopy_fallback:
            try:
                fallback_bars = fetch_bhavcopy_history(symbol, start, end)
            except TejHQError as error:
                fallback_bars = []
                primary_error = f"{primary_error or ''}; bhavcopy fallback failed: {error}".strip("; ")
            if fallback_bars:
                bars = fallback_bars
                source = "nse_bhavcopy"
        actions, actions_error = fetch_corporate_actions(symbol, api_key=api_key)
        validation = validate_history_bars(bars, expected_start=start, expected_end=end, actions=actions)
        storage = store_history_bars(
            symbol,
            bars,
            source=source,
            retrieved_at=retrieved_at,
            warnings=validation["warnings"] + ([actions_error] if actions_error else []),
            connect=connect,
        )
        results.append(
            {
                "symbol": symbol,
                "source": source,
                "primary_source": "tejhq",
                "fallback_used": source == "nse_bhavcopy",
                "primary_error": primary_error,
                "coverage": {
                    "first_date": validation["first_date"],
                    "last_date": validation["last_date"],
                    "bar_count": validation["bar_count"],
                    "missing_calendar_dates_count": validation["missing_calendar_dates_count"],
                    "corporate_actions_count": validation["corporate_actions_count"],
                    "prices_adjusted": validation["prices_adjusted"],
                    "sessions_unknown": validation["sessions_unknown"],
                },
                "validation": validation,
                "storage": storage,
                "retrieved_at": retrieved_at.isoformat(),
                "bars": (
                    [
                        {
                            "timestamp": f"{bar.date}T00:00:00Z",
                            "open": bar.open,
                            "high": bar.high,
                            "low": bar.low,
                            "close": bar.close,
                            "volume": bar.volume,
                        }
                        for bar in sorted(bars, key=lambda item: item.date)[-max_bars:]
                    ]
                    if include_bars
                    else None
                ),
                "data_note": "HISTORICAL EOD RESEARCH ONLY — not live quotes, not execution-grade.",
            }
        )

    stored_total = sum(item["storage"].get("stored", 0) for item in results)
    unavailable = [item["symbol"] for item in results if not item["coverage"]["bar_count"]]
    return {
        "source": "tejhq+nse_bhavcopy_fallback",
        "primary_source": "tejhq",
        "fallback_source": "nse_bhavcopy",
        "interval": "1d",
        "requested": {"symbols": [s.strip().upper() for s in symbols], "start": start.isoformat(), "end": end.isoformat()},
        "retrieved_at": retrieved_at.isoformat(),
        "symbols": results,
        "symbol_count": len(results),
        "stored_total": stored_total,
        "unavailable_symbols": unavailable,
        "data_note": "HISTORICAL EOD RESEARCH ONLY — not live quotes, not execution-grade.",
    }