"""Provider-neutral contract for dated macroeconomic and energy observations.

These are reference-series records, not live quote or OHLCV objects. They keep
period, frequency, unit, source and retrieval metadata explicit.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class SeriesStatus(str, Enum):
    HISTORICAL = "historical"
    UNAVAILABLE = "unavailable"


class ReferenceObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: date
    value: float | None
    unit: str = Field(min_length=1, max_length=80)
    frequency: str = Field(min_length=1, max_length=32)
    series_id: str = Field(min_length=1, max_length=80)
    series_name: str = Field(min_length=1, max_length=240)
    provider: str = Field(min_length=1, max_length=64)
    source_url: str = Field(min_length=1, max_length=1000)
    retrieved_at: datetime
    vintage_start: date | None = None
    vintage_end: date | None = None
    warnings: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("value")
    @classmethod
    def value_must_be_finite(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("value must be finite or null for a missing observation")
        return value

    @field_validator("unit", "frequency", "series_id", "series_name", "provider", "source_url")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("field cannot be blank")
        return value

    @field_validator("retrieved_at")
    @classmethod
    def retrieved_at_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("retrieved_at must include a timezone")
        return value

    @model_validator(mode="after")
    def vintage_bounds_must_be_ordered(self):
        if self.vintage_start and self.vintage_end and self.vintage_end < self.vintage_start:
            raise ValueError("vintage_end cannot precede vintage_start")
        return self


class ReferenceSeriesBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: SeriesStatus = SeriesStatus.HISTORICAL
    provider: str = Field(min_length=1, max_length=64)
    series_id: str = Field(min_length=1, max_length=80)
    series_name: str = Field(min_length=1, max_length=240)
    frequency: str = Field(min_length=1, max_length=32)
    unit: str = Field(min_length=1, max_length=80)
    source_url: str = Field(min_length=1, max_length=1000)
    retrieved_at: datetime
    observations: list[ReferenceObservation] = Field(max_length=5000)
    warnings: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("retrieved_at")
    @classmethod
    def retrieved_at_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("retrieved_at must include a timezone")
        return value

    @model_validator(mode="after")
    def observations_must_match_and_be_ordered(self):
        periods = []
        for row in self.observations:
            if row.provider != self.provider or row.series_id != self.series_id:
                raise ValueError("observation provider/series_id must match batch")
            if row.frequency != self.frequency or row.unit != self.unit:
                raise ValueError("observation frequency/unit must match batch")
            if row.period > self.retrieved_at.date():
                raise ValueError("observation period cannot be after retrieval date")
            periods.append(row.period)
        if len(periods) != len(set(periods)):
            raise ValueError("duplicate observation periods are not allowed")
        if periods != sorted(periods):
            raise ValueError("observations must be ordered by ascending period")
        return self


def parse_provider_value(value: Any) -> float | None:
    """Parse FRED/EIA values; their '.' missing marker is never converted to zero."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("provider observation is not numeric")
    if isinstance(value, str):
        value = value.strip()
        if value in {"", "."}:
            return None
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("provider observation is not numeric") from exc
    if not math.isfinite(parsed):
        raise ValueError("provider observation must be finite")
    return parsed
