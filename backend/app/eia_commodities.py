"""EIA daily crude spot-price adapter for read-only research.

The EIA API requires an API key in the query string. Use a redacted limiter
cache key and never include the request URL or key in raised errors. This
adapter exposes daily WTI/Brent spot benchmarks only, not MCX futures.
"""
from __future__ import annotations
import json, os, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone
from typing import Any, Iterable
from .http_guard import open_no_redirect
from .market_data import DataStatus
from .market_quotes import MarketQuote, unavailable_quote
from .provider_adapters import ProviderCapability, ProviderError, USER_AGENT, MAX_RESPONSE_BYTES, _utc_now

class EiaSpotPriceAdapter:
    capability = ProviderCapability(
        name="eia-daily-crude-spot", market_group="commodities",
        asset_classes=("commodity_benchmarks",), native_granularity="1d",
        preferred_status=DataStatus.HISTORICAL, requires_attestation=False,
        licensing_note="U.S. EIA public petroleum spot-price data; API key required; subject to EIA API terms and reuse policy.",
        limitations=(
            "Daily WTI Cushing and Europe Brent spot benchmarks only, in USD/barrel.",
            "Historical/reference observations only; not intraday quotes or futures.",
            "Does not represent MCX contracts, contract months, or Indian exchange prices.",
            "No bid/ask or order-book data.",
        ), credentials_required=True,
    )
    SERIES={"WTI":"RWTC","BRENT":"RBRTE"}
    def __init__(self, timeout_seconds: float=10.0):
        if not 1 <= timeout_seconds <= 30: raise ValueError("timeout_seconds must be between 1 and 30")
        self.timeout_seconds=timeout_seconds
    def _url(self, series: str, api_key: str) -> str:
        query=urllib.parse.urlencode({
            "frequency":"daily","data[0]":"value","facets[series][]":series,
            "sort[0][column]":"period","sort[0][direction]":"desc",
            "length":"1","api_key":api_key,
        })
        return "https://api.eia.gov/v2/petroleum/pri/spt/data/?"+query
    def _fetch_json(self, series: str, api_key: str) -> Any:
        request=urllib.request.Request(self._url(series,api_key),headers={
            "User-Agent":USER_AGENT,"Accept":"application/json"})
        try:
            with open_no_redirect(request,timeout=self.timeout_seconds) as response:
                raw=response.read(MAX_RESPONSE_BYTES)
        except urllib.error.HTTPError as exc:
            retry=exc.headers.get("Retry-After") if exc.headers else None
            detail=f"{self.capability.name} returned HTTP {exc.code}"
            if retry: detail+=f" (Retry-After: {retry}s)"
            raise ProviderError(detail) from None
        except (urllib.error.URLError,TimeoutError,OSError) as exc:
            raise ProviderError(f"{self.capability.name} request failed ({type(exc).__name__})") from None
        try: return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError,json.JSONDecodeError):
            raise ProviderError(f"{self.capability.name} returned invalid JSON") from None
    def _get_json(self,series: str,api_key: str) -> Any:
        from .provider_policy import LIMITER
        return LIMITER.call(self.capability.name,
            (self.capability.name,"petroleum/pri/spt/data",series,"daily","value"),
            lambda:self._fetch_json(series,api_key))
    def fetch_quote(self,*,symbol: str,name: str,asset_class: str="commodities",
                    exchange: str="EIA daily spot",currency: str="USD",
                    attested_sources: Iterable[str]=(),instrument_id: str|None=None) -> MarketQuote:
        retrieved=_utc_now(); normalized=symbol.strip().upper()
        series=self.SERIES.get(normalized); key=os.environ.get("EIA_API_KEY","").strip()
        def unavailable(reason: str):
            return unavailable_quote(symbol=symbol,name=name,asset_class=asset_class,
                market_group="commodities",exchange=exchange,currency="USD",
                source=self.capability.name,reason=reason,timestamp=retrieved,
                instrument_id=instrument_id)
        if series is None:
            return unavailable("EIA mapping is limited to WTI and Brent daily spot benchmarks; MCX futures and precious-metal instruments are not mapped")
        if not key: return unavailable("EIA_API_KEY is not configured on the backend")
        try:
            payload=self._get_json(series,key)
            rows=payload.get("response",{}).get("data") if isinstance(payload,dict) else None
            if not isinstance(rows,list) or not rows: raise ProviderError("EIA response contained no daily observation")
            row=rows[0]
            if not isinstance(row,dict) or row.get("series")!=series:
                raise ProviderError("EIA response series did not match the requested benchmark")
            raw=row.get("value")
            if isinstance(raw,bool): raise ProviderError("EIA returned an invalid spot value")
            try: value=float(raw)
            except (TypeError,ValueError): raise ProviderError("EIA returned an invalid spot value") from None
            if not (0 < value < float("inf")): raise ProviderError("EIA returned a non-positive or non-finite spot value")
            observed=datetime.strptime(str(row.get("period")),"%Y-%m-%d").replace(tzinfo=timezone.utc)
            if observed>retrieved: raise ProviderError("EIA observation date is in the future")
        except (ProviderError,TypeError,ValueError,OverflowError) as exc:
            return unavailable(str(exc))
        return MarketQuote(symbol=normalized,name=name,asset_class=asset_class,
            market_group="commodities",exchange="EIA daily spot",currency="USD",
            instrument_id=instrument_id,price_unit="USD per barrel",
            benchmark="WTI Cushing daily spot" if normalized=="WTI" else "Europe Brent daily spot",
            last=value,timestamp=observed,retrieved_at=retrieved,status=DataStatus.HISTORICAL,
            source=self.capability.name,quote_type="close")
