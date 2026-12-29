"""Yahoo Finance chart endpoint adapter for historical research data.

This adapter is community-facing and best-effort, not an official Yahoo API.
It is rate-limited/provider-dependent and must not be treated as execution-grade
or guaranteed real-time data. It returns normalized bars only.
"""
from __future__ import annotations

import asyncio
import json
import math
import urllib.error
import urllib.parse
import urllib.request
from .http_guard import open_no_redirect
from datetime import datetime, timezone
from typing import Any

from .market_data import DataStatus, MarketDataBatch, OHLCVBar

_INTERVALS = {"15m": "15m", "1h": "1h", "4h": "1h", "1d": "1d"}
_PERIODS = {"15m": "5d", "1h": "1mo", "4h": "3mo", "1d": "5y"}


def _aggregate_complete_utc_4h_bars(hourly_bars: list[OHLCVBar]) -> list[OHLCVBar]:
    """Aggregate complete four-hour buckets aligned to UTC epoch boundaries.

    Incomplete buckets are omitted rather than filling or interpolating missing
    hours. Duplicate hourly timestamps are rejected.
    """
    ordered = sorted(hourly_bars, key=lambda bar: bar.timestamp.astimezone(timezone.utc))
    timestamps = [bar.timestamp.astimezone(timezone.utc) for bar in ordered]
    if len(timestamps) != len(set(timestamps)):
        raise ValueError("Yahoo 4h aggregation rejected duplicate hourly timestamps")
    buckets: dict[int, dict[int, OHLCVBar]] = {}
    for bar, stamp in zip(ordered, timestamps):
        if stamp.minute or stamp.second or stamp.microsecond:
            raise ValueError("Yahoo 4h aggregation requires hourly timestamps on exact UTC hour boundaries")
        epoch = int(stamp.timestamp())
        bucket_start = (epoch // 14400) * 14400
        hour_offset = (epoch - bucket_start) // 3600
        buckets.setdefault(bucket_start, {})[hour_offset] = bar

    aggregated: list[OHLCVBar] = []
    for bucket_start in sorted(buckets):
        hours = buckets[bucket_start]
        if set(hours) != {0, 1, 2, 3}:
            continue
        first, second, third, fourth = (hours[index] for index in range(4))
        aggregated.append(OHLCVBar(
            timestamp=datetime.fromtimestamp(bucket_start, tz=timezone.utc),
            open=first.open,
            high=max(bar.high for bar in (first, second, third, fourth)),
            low=min(bar.low for bar in (first, second, third, fourth)),
            close=fourth.close,
            volume=sum(bar.volume for bar in (first, second, third, fourth)),
            adjusted_close=fourth.adjusted_close,
        ))
    if not aggregated:
        raise ValueError("No complete UTC-aligned 4h candles returned; missing hourly intervals are not filled")
    return aggregated


class YahooFinanceAdapter:
    """Fetch Yahoo chart OHLCV data without an API key; best-effort only."""

    name = "yahoo-finance-chart"

    def __init__(self, timeout_seconds: float = 10.0):
        if not 1 <= timeout_seconds <= 30:
            raise ValueError("timeout_seconds must be between 1 and 30")
        self.timeout_seconds = timeout_seconds

    async def get_bars(self, symbol: str, interval: str = "1d", limit: int = 100) -> MarketDataBatch:
        symbol = symbol.strip().upper()
        if not symbol or len(symbol) > 32:
            raise ValueError("symbol must contain 1 to 32 characters")
        if interval not in _INTERVALS:
            raise ValueError("interval must be one of 15m, 1h, 4h, 1d")
        if not 1 <= limit <= 5000:
            raise ValueError("limit must be between 1 and 5000")
        payload = await asyncio.to_thread(self._fetch_chart, symbol, interval)
        try:
            result = payload["chart"]["result"][0]
            timestamps = result.get("timestamp") or []
            quote = result["indicators"]["quote"][0]
            adjusted_close_values = (result.get("indicators", {}).get("adjclose") or [{}])[0].get("adjclose") or []
            bars = []
            for i, stamp in enumerate(timestamps):
                values = [quote.get(key, [])[i] if i < len(quote.get(key, [])) else None
                          for key in ("open", "high", "low", "close", "volume")]
                if any(value is None for value in values[:4]) or values[4] is None:
                    continue
                if any(isinstance(value, bool) for value in values):
                    continue
                if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) or not math.isfinite(stamp):
                    continue
                try:
                    numeric = [float(value) for value in values]
                except (TypeError, ValueError, OverflowError):
                    continue
                if not all(math.isfinite(value) for value in numeric):
                    continue
                open_value, high_value, low_value, close_value, volume = numeric
                if (min(open_value, high_value, low_value, close_value) <= 0
                        or volume < 0
                        or high_value < max(open_value, low_value, close_value)
                        or low_value > min(open_value, high_value, close_value)):
                    continue
                try:
                    observed = datetime.fromtimestamp(stamp, tz=timezone.utc)
                except (OverflowError, OSError, ValueError, TypeError):
                    continue
                bars.append(OHLCVBar(
                    timestamp=observed,
                    open=open_value, high=high_value, low=low_value,
                    close=close_value, volume=volume,
                    adjusted_close=(float(adjusted_close_values[i])
                                    if i < len(adjusted_close_values)
                                    and adjusted_close_values[i] is not None
                                    and not isinstance(adjusted_close_values[i], bool)
                                    and isinstance(adjusted_close_values[i], (int, float))
                                    and math.isfinite(float(adjusted_close_values[i]))
                                    and float(adjusted_close_values[i]) > 0 else None),
                ))
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ValueError("Yahoo response did not contain valid OHLCV chart data") from exc
        if interval == "4h":
            bars = _aggregate_complete_utc_4h_bars(bars)
        bars = bars[-limit:]
        if not bars:
            raise ValueError(f"No OHLCV bars returned for {symbol}; verify symbol and provider availability")
        return MarketDataBatch(
            symbol=symbol,
            interval=interval,
            status=DataStatus.HISTORICAL,
            source=self.name,
            retrieved_at=datetime.now(timezone.utc),
            bars=bars,
            warnings=[
                "Best-effort Yahoo Finance chart data; provider availability and licensing may change.",
                "Historical research data only; not guaranteed real-time or suitable for execution.",
            ] + (
                ["4h candles aggregated from complete UTC-aligned 1h bars; incomplete buckets omitted, never filled."]
                if interval == "4h" else []
            ),
        )

    def get_bars_sync(self, symbol: str, interval: str = "1d", limit: int = 100) -> MarketDataBatch:
        """Synchronous wrapper for callers without an event loop."""
        import asyncio

        return asyncio.run(self.get_bars(symbol, interval, limit))

    def _fetch_chart(self, symbol: str, interval: str) -> dict[str, Any]:
        encoded_symbol = urllib.parse.quote(symbol, safe="")
        query = urllib.parse.urlencode({
            "interval": _INTERVALS[interval],
            "range": _PERIODS[interval],
            "events": "history",
        })
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded_symbol}?{query}"

        def fetch() -> dict[str, Any]:
            request = urllib.request.Request(
                url, headers={"User-Agent": "MARKET-MIND-AI research adapter/1.0"}
            )
            try:
                with open_no_redirect(request, timeout=self.timeout_seconds) as response:
                    raw = response.read(8_000_000)
            except urllib.error.HTTPError as exc:
                from .provider_adapters import ProviderError

                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                detail = f"yahoo-chart returned HTTP {exc.code}"
                if retry_after:
                    detail += f" (Retry-After: {retry_after}s)"
                raise ProviderError(detail) from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                from .provider_adapters import ProviderError

                raise ProviderError(f"yahoo-chart request failed: {exc}") from exc
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise RuntimeError("Yahoo Finance returned invalid JSON") from exc
            # Validate chart.error inside fetch() so cached responses are
            # checked too; previously this ran only on unreachable code
            # after the limiter return, so error payloads bypassed it.
            if isinstance(data, dict):
                chart_error = (data.get("chart") or {}).get("error")
                if chart_error:
                    description = (
                        chart_error.get("description", "unknown error")
                        if isinstance(chart_error, dict) else str(chart_error)
                    )
                    raise RuntimeError(f"Yahoo Finance chart error: {description}")
            return data

        from .provider_policy import LIMITER

        # Map both Yahoo-based four-market adapters to a pacing policy. The
        # legacy source name is also accepted for direct adapter use.
        provider = "yahoo-us-equities" if not (
            encoded_symbol.endswith(".NS") or encoded_symbol.endswith(".BO")
            or encoded_symbol.startswith("^NSE") or encoded_symbol.startswith("^BSE")
        ) else "yahoo-india-nse-bse"
        cached = LIMITER.call(provider, ("yahoo-chart", url), fetch)
        if isinstance(cached, dict):
            return cached
        raise RuntimeError("Yahoo Finance returned an unexpected response type")
