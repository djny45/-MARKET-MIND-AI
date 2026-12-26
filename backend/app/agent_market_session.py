"""Read-only market-session evidence using reverse-engineered Yahoo public endpoints.

Endpoint contract verified by the repository's `reverse-api-engineer` capture
(`3536db551f87`, Yahoo Finance public quote page):
  * `GET query2.finance.yahoo.com/v8/finance/chart/{symbol}` — public chart/meta,
    no session cookie or crumb required. Supplies exchangeName, currency,
    exchangeTimezoneName, regularMarketTime and chartPreviousClose.
  * `GET fc.yahoo.com/` + `GET .../v1/test/getcrumb` + `GET .../v7/finance/quote`
    — unofficial quote snapshot with marketState (session), requires a session
    cookie and crumb token. Treated as best-effort; if crumb/cookie bootstrap is
    blocked, marketState is explicitly UNAVAILABLE and never guessed.

No user credentials, paid APIs, brokers or order endpoints are used. All
requests pass through the existing `http_guard.open_no_redirect` and
`provider_policy.LIMITER`; nothing is written to database.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlencode
from urllib.request import Request

from .http_guard import open_no_redirect
from .provider_adapters import USER_AGENT

CHART_URL = "https://query2.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1d&region=US&lang=en-US"
BOOTSTRAP_URL = "https://fc.yahoo.com/"
CRUMB_URL = "https://query2.finance.yahoo.com/v1/test/getcrumb"
QUOTE_URL = "https://query2.finance.yahoo.com/v7/finance/quote"
QUOTE_FIELDS = "regularMarketPrice,marketState,exchangeName,currency,regularMarketTime,chartPreviousClose"
MAX_RESPONSE_BYTES = 1_000_000
ALLOWED_MARKET_STATES = frozenset({"REGULAR", "CLOSED", "PRE", "POST", "PREPRE", "POSTPOST"})


def _headers(cookie: str | None = None) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if cookie:
        headers["Cookie"] = cookie
    return headers


def _get(url: str, *, opener=open_no_redirect, cookie: str | None = None) -> tuple[str, Any]:
    request = Request(url, headers=_headers(cookie))
    with opener(request, timeout=8) as response:
        raw = response.read(MAX_RESPONSE_BYTES).decode("utf-8")
        return raw, response


def _cookie_header(response: Any) -> str:
    headers = response.headers
    values = headers.get_all("Set-Cookie") if hasattr(headers, "get_all") else [headers.get("Set-Cookie")]
    pairs = []
    for header in (values or []):
        part = str(header).split(";", 1)[0].strip()
        if "=" in part and part not in pairs:
            pairs.append(part)
    return "; ".join(pairs)


def market_session_evidence(
    symbol: str, *, opener=open_no_redirect, allow_v7_quote: bool = True,
) -> dict[str, Any]:
    """Return observed chart metadata plus best-effort v7 market state."""
    from .provider_policy import LIMITER

    normalized = str(symbol or "").strip().upper()
    if not normalized or len(normalized) > 32:
        raise ValueError("symbol must contain 1 to 32 characters")
    retrieved_at = datetime.now(timezone.utc).isoformat()
    url = CHART_URL.format(symbol=quote(normalized, safe=""))
    try:
        raw, _ = LIMITER.call("yahoo-us-equities", ("yahoo-chart-meta", url),
                              lambda: _get(url, opener=opener))
        payload = json.loads(raw)
        result = (payload.get("chart") or {}).get("result") or []
        meta = result[0].get("meta") or {} if result else {}
        if not isinstance(meta, dict) or not meta:
            raise ValueError("chart meta unavailable")
    except Exception as exc:  # noqa: BLE001 - explicit unavailable, never fabricate
        return {
            "status": "UNAVAILABLE", "symbol": normalized,
            "market_state": "UNAVAILABLE", "market_state_classification": "UNAVAILABLE",
            "reason": f"chart meta unavailable ({type(exc).__name__}: {exc})",
            "provenance": {"provider": "yahoo-us-equities", "endpoint": "/v8/finance/chart",
                           "status": "HISTORICAL", "retrieved_at": retrieved_at},
        }
    event_time = meta.get("regularMarketTime")
    try:
        regular_market_time = (
            datetime.fromtimestamp(float(event_time), tz=timezone.utc).isoformat()
            if isinstance(event_time, (int, float)) and not isinstance(event_time, bool) else None
        )
    except (ValueError, OverflowError, OSError):
        regular_market_time = None
    previous_close = meta.get("chartPreviousClose")
    if isinstance(previous_close, bool) or not isinstance(previous_close, (int, float)):
        previous_close = None
    observed = {
        "exchange_name": meta.get("exchangeName") if isinstance(meta.get("exchangeName"), str) else None,
        "exchange_timezone": meta.get("exchangeTimezoneName") if isinstance(meta.get("exchangeTimezoneName"), str) else None,
        "currency": meta.get("currency") if isinstance(meta.get("currency"), str) else None,
        "regular_market_time": regular_market_time,
        "previous_close": previous_close,
    }
    market_state, state_reason, state_endpoint = "UNAVAILABLE", "v7 quote not attempted", None
    if allow_v7_quote:
        try:
            _, bootstrap_resp = LIMITER.call("yahoo-us-equities", ("yahoo-cookie-bootstrap", BOOTSTRAP_URL),
                                             lambda: _get(BOOTSTRAP_URL, opener=opener))
            cookie = _cookie_header(bootstrap_resp)
            if not cookie:
                raise ValueError("no session cookie returned")
            crumb_raw, _ = LIMITER.call("yahoo-us-equities", ("yahoo-crumb", CRUMB_URL),
                                        lambda: _get(CRUMB_URL, opener=opener, cookie=cookie))
            crumb = crumb_raw.strip()
            if not crumb or len(crumb) > 128:
                raise ValueError("crumb token missing or invalid")
            quote_url = QUOTE_URL + "?" + urlencode({
                "symbols": normalized, "fields": QUOTE_FIELDS, "formatted": "false",
                "lang": "en-US", "region": "US", "crumb": crumb,
            })
            quote_raw, _ = LIMITER.call("yahoo-us-equities", ("yahoo-v7-quote", normalized),
                                        lambda: _get(quote_url, opener=opener, cookie=cookie))
            quote_payload = json.loads(quote_raw)
            rows = (quote_payload.get("quoteResponse") or {}).get("result") or []
            state = rows[0].get("marketState") if rows else None
            market_state = state if state in ALLOWED_MARKET_STATES else "UNAVAILABLE"
            state_endpoint = "/v7/finance/quote"
            state_reason = None if market_state != "UNAVAILABLE" else "marketState not reported by provider"
        except Exception as exc:  # noqa: BLE001 - crumb flow is best-effort, never guessed
            market_state = "UNAVAILABLE"
            state_reason = f"v7 marketState unavailable ({type(exc).__name__})"
    return {
        "status": "OBSERVED",
        "symbol": normalized,
        "observed": observed,
        "observed_classification": "OBSERVED",
        "market_state": market_state,
        "market_state_classification": "OBSERVED" if market_state in ALLOWED_MARKET_STATES else "UNAVAILABLE",
        "market_state_reason": state_reason,
        "provenance": {
            "provider": "yahoo-us-equities",
            "endpoints": ["/v8/finance/chart"] + (["/v1/test/getcrumb", state_endpoint] if state_endpoint else []),
            "status": "HISTORICAL",
            "retrieved_at": retrieved_at,
            "licensing_note": "Unofficial public-facing endpoint; research only, no redistribution claim.",
        },
    }
