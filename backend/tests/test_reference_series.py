import unittest
from datetime import date, datetime, timezone

from pydantic import ValidationError

from app.reference_series import (
    ReferenceObservation,
    ReferenceSeriesBatch,
    SeriesStatus,
    parse_provider_value,
)


def row(period="2026-12-01", value=86.72, vintage_start="2026-12-03", vintage_end="2026-12-03"):
    return ReferenceObservation(
        period=period, value=value, unit="USD/barrel", frequency="daily",
        series_id="DCOILWTICO", series_name="WTI Cushing",
        provider="fred", source_url="https://fred.stlouisfed.org/series/DCOILWTICO",
        retrieved_at=datetime(2026, 12, 4, tzinfo=timezone.utc),
        vintage_start=vintage_start, vintage_end=vintage_end,
    )


class ProviderValueParsingTests(unittest.TestCase):
    def test_dot_marker_is_missing_not_zero(self):
        self.assertIsNone(parse_provider_value("."))
        self.assertIsNone(parse_provider_value(None))

    def test_empty_string_is_missing(self):
        self.assertIsNone(parse_provider_value(" "))

    def test_numeric_string_is_parsed(self):
        self.assertEqual(parse_provider_value("86.72"), 86.72)

    def test_non_numeric_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_provider_value("N/A")

    def test_bool_is_not_a_numeric_observation(self):
        for value in (True, False):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_provider_value(value)

    def test_non_finite_is_rejected(self):
        for value in ("nan", "inf", "-inf"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_provider_value(value)


class ReferenceObservationTests(unittest.TestCase):
    def test_accepts_aware_retrieval_and_vintage(self):
        self.assertEqual(row().period, date(2026, 12, 1))

    def test_rejects_naive_retrieval_time(self):
        with self.assertRaises(ValidationError):
            ReferenceObservation(
                period="2026-12-01", value=86.72, unit="USD/barrel",
                frequency="daily", series_id="DCOILWTICO",
                series_name="WTI Cushing", provider="fred",
                source_url="https://fred.stlouisfed.org/series/DCOILWTICO",
                retrieved_at=datetime(2026, 12, 4),
            )

    def test_rejects_reversed_vintage_window(self):
        with self.assertRaises(ValidationError):
            row(vintage_start="2026-12-04", vintage_end="2026-12-03")

    def test_unavailable_value_can_be_null(self):
        self.assertIsNone(row(value=None).value)

    def test_rejects_non_finite_value(self):
        with self.assertRaises(ValidationError):
            row(value=float("nan"))


class ReferenceSeriesBatchTests(unittest.TestCase):
    def build(self, observations):
        return ReferenceSeriesBatch(
            status=SeriesStatus.HISTORICAL, provider="fred",
            series_id="DCOILWTICO", series_name="WTI Cushing",
            frequency="daily", unit="USD/barrel",
            source_url="https://fred.stlouisfed.org/series/DCOILWTICO",
            retrieved_at=datetime(2026, 12, 4, tzinfo=timezone.utc),
            observations=observations,
        )

    def test_accepts_ascending_dated_observations(self):
        self.assertEqual(len(self.build([
            row("2026-11-30"), row("2026-12-01")
        ]).observations), 2)

    def test_rejects_duplicate_periods(self):
        with self.assertRaises(ValidationError):
            self.build([row(), row()])

    def test_rejects_out_of_order_periods(self):
        with self.assertRaises(ValidationError):
            self.build([row("2026-12-02"), row("2026-12-01")])

    def test_rejects_future_period(self):
        with self.assertRaises(ValidationError):
            self.build([row("2026-12-05")])

    def test_rejects_mismatched_provider_or_series(self):
        bad = row().model_copy(update={"provider": "eia"})
        with self.assertRaises(ValidationError):
            self.build([bad])

    def test_rejects_mismatched_unit_or_frequency(self):
        bad = row().model_copy(update={"unit": "percent"})
        with self.assertRaises(ValidationError):
            self.build([bad])


if __name__ == "__main__":
    unittest.main()
