"""Keyless public macro and official-series backups.

Three verified sources are covered:

* World Bank indicator series (annual macro statistics).
* IMF DataMapper series (annual macro statistics and projections).
* US Treasury Fiscal Data (published average interest rates).

These are *periodic observations*, not quotes. A provider supplies a period
label such as ``2024`` or ``2026-11-30``; this module never converts it into a
fabricated intraday instant. Every observation keeps its own period, and the
envelope carries ``retrieved_at`` separately. Failed or empty responses become
``UNAVAILABLE`` with a reason; no value is interpolated or invented.
"""
from __future__ import annotations

import math
import re
import urllib.error
import urllib.parse
import urllib.request
from .http_guard import open_no_redirect
from datetime import datetime, timezone
from typing import Any

from .provider_adapters import USER_AGENT, ProviderError
from .public_data_backups import register_backup_policies

_MAX_BYTES = 4_000_000
_CODE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _get_json(provider: str, url: str) -> Any:
    """Fetch JSON under the shared limiter. This is the single test seam."""
    from .provider_policy import LIMITER

    register_backup_policies()

    def call() -> Any:
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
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
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProviderError(f"{provider} returned non-UTF-8 data") from exc
    try:
        import json

        return json.loads(call())
    except (json.JSONDecodeError, ValueError) as exc:
        raise ProviderError(f"{provider} returned invalid JSON") from exc


def _validate(country: str, indicator: str, limit: int, *, country_len: tuple[int, int]) -> tuple[str, str]:
    cleaned_country = country.strip().upper()
    cleaned_indicator = indicator.strip().upper()
    if not country_len[0] <= len(cleaned_country) <= country_len[1] or not _CODE.match(cleaned_country):
        raise ValueError("country must be a short country/area code")
    if not _CODE.match(cleaned_indicator):
        raise ValueError("indicator must contain only letters, digits, dots, dashes or underscores")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    return cleaned_country, cleaned_indicator


def _envelope(
    *, source: str, country: str, indicator: str,
    observations: list[dict[str, Any]], note: str, reason: str | None = None,
) -> dict[str, Any]:
    usable = bool(observations)
    return {
        "source": source,
        "country": country,
        "indicator": indicator,
        "observations": observations,
        "count": len(observations),
        "status": "historical" if usable else "unavailable",
        "status_label": "HISTORICAL" if usable else "UNAVAILABLE",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "event_time": None,
        "note": note,
        **({"reason": reason} if reason else {}),
        "execution": {"broker_execution": False, "real_money": False},
    }


def world_bank_series(
    country: str = "US", indicator: str = "NY.GDP.MKTP.CD", limit: int = 20,
) -> dict[str, Any]:
    """World Bank indicator observations, most recent periods first."""
    country_code, indicator_code = _validate(
        country, indicator, limit, country_len=(2, 3)
    )
    end_year = datetime.now(timezone.utc).year
    query = urllib.parse.urlencode({
        "format": "json", "per_page": limit,
        "date": f"2000:{end_year}",
    })
    url = (
        "https://api.worldbank.org/v2/country/"
        f"{urllib.parse.quote(country_code)}/indicator/"
        f"{urllib.parse.quote(indicator_code)}?{query}"
    )
    try:
        payload = _get_json("worldbank-public", url)
        rows = payload[1] if isinstance(payload, list) and len(payload) > 1 else None
        if not isinstance(rows, list):
            raise ProviderError("World Bank response did not contain an observation table")
        observations = []
        for row in rows[:limit]:
            if not isinstance(row, dict):
                continue
            value = _finite(row.get("value"))
            period = str(row.get("date") or "").strip()
            if value is None or not period:
                continue
            observations.append({
                "period": period, "value": value,
                "unit": row.get("unit") or None,
                "indicator": (row.get("indicator") or {}).get("value")
                if isinstance(row.get("indicator"), dict) else None,
                "country": (row.get("country") or {}).get("value")
                if isinstance(row.get("country"), dict) else country_code,
            })
        if not observations:
            raise ProviderError("World Bank returned no usable observations for that series")
        return _envelope(
            source="worldbank-public", country=country_code, indicator=indicator_code,
            observations=observations,
            note=(
                "Annual/periodic official series. 'period' is the published "
                "observation label; no intraday event time is invented."
            ),
        )
    except (ProviderError, ValueError, TypeError, IndexError) as exc:
        return _envelope(
            source="worldbank-public", country=country_code, indicator=indicator_code,
            observations=[], reason=str(exc),
            note="Annual/periodic official series; no value is invented when unavailable.",
        )


def imf_series(
    country: str = "USA", indicator: str = "NGDP_RPCH", limit: int = 20,
) -> dict[str, Any]:
    """IMF DataMapper series, most recent periods first."""
    country_code, indicator_code = _validate(
        country, indicator, limit, country_len=(3, 3)
    )
    url = (
        "https://www.imf.org/external/datamapper/api/v1/"
        f"{urllib.parse.quote(indicator_code)}/{urllib.parse.quote(country_code)}"
    )
    try:
        payload = _get_json("imf-public", url)
        values = payload.get("values", {}) if isinstance(payload, dict) else {}
        series = values.get(indicator_code, {}) if isinstance(values, dict) else {}
        periods = series.get(country_code) if isinstance(series, dict) else None
        if not isinstance(periods, dict):
            raise ProviderError("IMF returned no series for that country and indicator")
        observations = []
        for period, raw in sorted(periods.items(), key=lambda item: str(item[0]), reverse=True)[:limit]:
            value = _finite(raw)
            if value is None:
                continue
            observations.append({"period": str(period), "value": value, "unit": None})
        if not observations:
            raise ProviderError("IMF returned no usable observations for that series")
        return _envelope(
            source="imf-public", country=country_code, indicator=indicator_code,
            observations=observations,
            note=(
                "Annual/periodic IMF series, which may include projections. "
                "'period' is the published label; no intraday event time is invented."
            ),
        )
    except (ProviderError, ValueError, TypeError) as exc:
        return _envelope(
            source="imf-public", country=country_code, indicator=indicator_code,
            observations=[], reason=str(exc),
            note="Annual/periodic IMF series; no value is invented when unavailable.",
        )


def treasury_series(limit: int = 20) -> dict[str, Any]:
    """US Treasury published average interest rates, most recent first."""
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    query = urllib.parse.urlencode({
        "page[size]": limit, "sort": "-record_date",
    })
    url = (
        "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/"
        f"v2/accounting/od/avg_interest_rates?{query}"
    )
    try:
        payload = _get_json("treasury-fiscal", url)
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise ProviderError("US Treasury response did not contain a data table")
        observations = []
        for row in rows[:limit]:
            if not isinstance(row, dict):
                continue
            value = _finite(row.get("avg_interest_rate_amt"))
            period = str(row.get("record_date") or "").strip()
            if value is None or not period:
                continue
            observations.append({
                "period": period, "value": value, "unit": "percent",
                "security": row.get("security_desc"),
                "security_type": row.get("security_type_desc"),
            })
        if not observations:
            raise ProviderError("US Treasury returned no usable observations")
        return _envelope(
            source="treasury-fiscal", country="US", indicator="AVG_INTEREST_RATE",
            observations=observations,
            note=(
                "Official published monthly average interest rates. 'period' is "
                "the record date; no intraday event time is invented."
            ),
        )
    except (ProviderError, ValueError, TypeError) as exc:
        return _envelope(
            source="treasury-fiscal", country="US", indicator="AVG_INTEREST_RATE",
            observations=[], reason=str(exc),
            note="Official published series; no value is invented when unavailable.",
        )
