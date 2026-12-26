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
import math
import re
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .http_guard import open_no_redirect
from .provider_adapters import USER_AGENT

CHART_URL = "https://query2.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1d&region=US&lang=en-US"
BOOTSTRAP_URL = "https://fc.yahoo.com/"
CRUMB_URL = "https://query2.finance.yahoo.com/v1/test/getcrumb"
QUOTE_URL = "https://query2.finance.yahoo.com/v7/finance/quote"
QUOTE_FIELDS = "regularMarketPrice,marketState,exchangeName,currency,regularMarketTime,chartPreviousClose"
MAX_RESPONSE_BYTES = 1_000_000
ALLOWED_MARKET_STATES = frozenset({"REGULAR", "CLOSED", "PRE", "POST", "PREPRE", "POSTPOST"})
MAX_YAHOO_HOPS = 2
CONSENT_URL = "https://guce.yahoo.com/consent"
COLLECT_CONSENT_URL = "https://consent.yahoo.com/v2/collectConsent"
COPY_CONSENT_URL = "https://guce.yahoo.com/copyConsent"


class _YahooRedirect(Exception):
    """Internal bounded Yahoo-only redirect target (never logged verbatim)."""

    def __init__(self, location: str) -> None:
        super().__init__("yahoo redirect")
        self.location = location


class _CaptureYahooRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise _YahooRedirect(newurl)


def _yahoo_host(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (host == "yahoo.com" or host.endswith(".yahoo.com"))


def _headers(cookie: str | None = None) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if cookie:
        headers["Cookie"] = cookie
    return headers


def _get(url: str, *, opener=open_no_redirect, cookie: str | None = None,
         allow_yahoo_redirects: bool = False, method: str = "GET",
         form: dict[str, str] | None = None) -> tuple[str, Any]:
    """Bounded read-only request; optional Yahoo-only redirect chain."""
    if not _yahoo_host(url):
        raise ValueError("only https Yahoo domains are permitted")
    current = url
    redirect_opener = build_opener(_CaptureYahooRedirect())
    effective_opener = redirect_opener if allow_yahoo_redirects else opener
    for hop in range(MAX_YAHOO_HOPS + 1):
        body = None
        if form is not None:
            body = urlencode(form).encode("utf-8")
        request = Request(
            current, data=body, method=method,
            headers={**_headers(cookie),
                     **({"Content-Type": "application/x-www-form-urlencoded"} if body else {})},
        )
        try:
            with (effective_opener.open(request, timeout=8)
                  if hasattr(effective_opener, "open") else effective_opener(request, timeout=8)) as response:
                return response.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace"), response
        except _YahooRedirect as redirect:
            if not allow_yahoo_redirects or hop >= MAX_YAHOO_HOPS or not _yahoo_host(redirect.location):
                raise ValueError("redirect blocked outside bounded Yahoo allowlist") from None
            current = redirect.location
        except HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308) and allow_yahoo_redirects and hop < MAX_YAHOO_HOPS:
                location = exc.headers.get("Location") if exc.headers else None
                if location and _yahoo_host(location):
                    current = location
                    continue
            raise
    raise ValueError("redirect hop limit exceeded")


def _consent_cookie(*, opener=open_no_redirect) -> str:
    """Apache-2.0 yfinance-inspired CSRF consent fallback (stdlib only).

    Methodology reference: ranaroussi/yfinance (Apache-2.0), cookie strategy
    ``csrf``. No source code copied; requests remain bounded to Yahoo domains.
    """
    html, response = _get(CONSENT_URL, opener=opener, allow_yahoo_redirects=True)
    cookie = _cookie_header(response)
    csrf = re.search(r'name=["\']csrfToken["\'][^>]*value=["\']([^"\']+)', html)
    session = re.search(r'name=["\']sessionId["\'][^>]*value=["\']([^"\']+)', html)
    if not (csrf and session):
        raise ValueError("consent tokens not present")
    csrf_token, session_id = csrf.group(1), session.group(1)
    form = {
        "agree": "agree", "consentUUID": "default", "sessionId": session_id,
        "csrfToken": csrf_token, "originalDoneUrl": "https://finance.yahoo.com/",
        "namespace": "yahoo",
    }
    _, post_resp = _get(
        COLLECT_CONSENT_URL + "?" + urlencode({"sessionId": session_id}),
        opener=opener, cookie=cookie, method="POST", form=form,
        allow_yahoo_redirects=True,
    )
    _, copy_resp = _get(
        COPY_CONSENT_URL + "?" + urlencode({"sessionId": session_id}),
        opener=opener, cookie=cookie, form=form, allow_yahoo_redirects=True,
    )
    combined = _cookie_header(post_resp) or _cookie_header(copy_resp) or cookie
    if not combined:
        raise ValueError("consent flow returned no cookie")
    return combined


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
    allow_consent_fallback: bool = True,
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
        strategies = [
            ("basic", BOOTSTRAP_URL, "https://query1.finance.yahoo.com/v1/test/getcrumb"),
        ]
        if allow_consent_fallback:
            strategies.append(("csrf", CONSENT_URL, "https://query2.finance.yahoo.com/v1/test/getcrumb"))
        last_error = "no strategy attempted"
        for strategy, bootstrap, crumb_url in strategies:
            try:
                if strategy == "basic":
                    _, bootstrap_resp = LIMITER.call(
                        "yahoo-us-equities", ("yahoo-cookie-bootstrap", bootstrap),
                        lambda: _get(bootstrap, opener=opener),
                    )
                    cookie = _cookie_header(bootstrap_resp)
                    if not cookie:
                        raise ValueError("no session cookie returned")
                else:
                    cookie = LIMITER.call(
                        "yahoo-us-equities", ("yahoo-cookie-consent", bootstrap),
                        lambda: _consent_cookie(opener=opener),
                    )
                crumb_raw, _ = LIMITER.call(
                    "yahoo-us-equities", ("yahoo-crumb", strategy, crumb_url),
                    lambda: _get(crumb_url, opener=opener, cookie=cookie),
                )
                crumb = crumb_raw.strip()
                if not crumb or len(crumb) > 128 or "<html>" in crumb.lower():
                    raise ValueError("crumb token missing or invalid")
                quote_url = QUOTE_URL + "?" + urlencode({
                    "symbols": normalized, "fields": QUOTE_FIELDS, "formatted": "false",
                    "lang": "en-US", "region": "US", "crumb": crumb,
                })
                quote_raw, _ = LIMITER.call(
                    "yahoo-us-equities", ("yahoo-v7-quote", normalized, strategy),
                    lambda: _get(quote_url, opener=opener, cookie=cookie),
                )
                quote_payload = json.loads(quote_raw)
                rows = (quote_payload.get("quoteResponse") or {}).get("result") or []
                state = rows[0].get("marketState") if rows else None
                if state not in ALLOWED_MARKET_STATES:
                    raise ValueError("marketState not reported by provider")
                market_state = state
                state_endpoint = "/v7/finance/quote"
                state_reason = None
                break
            except Exception as exc:  # noqa: BLE001 - best-effort strategies, never guess
                last_error = f"{strategy} strategy unavailable ({type(exc).__name__})"
        if market_state == "UNAVAILABLE":
            state_reason = f"v7 marketState unavailable: {last_error}"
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
