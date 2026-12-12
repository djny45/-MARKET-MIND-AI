import unittest

from app.market_structure import analyze_market_structure


class MarketStructureTests(unittest.TestCase):
    def test_fvg_detected_only_after_third_bar_closes(self):
        result = analyze_market_structure(
            high=[10, 11, 13], low=[9, 10, 12], close=[9.5, 10.5, 12.5],
            swing_length=1,
        )
        self.assertEqual(len(result["fair_value_gaps"]), 1)
        gap = result["fair_value_gaps"][0]
        self.assertEqual(gap["direction"], "bullish")
        self.assertEqual(gap["created_at"], 2)
        self.assertEqual(gap["top"], 12)
        self.assertEqual(gap["bottom"], 10)

    def test_confirmed_swing_is_not_available_before_right_window(self):
        result = analyze_market_structure(
            high=[9, 10, 15, 11, 10, 12, 9],
            low=[8, 9, 10, 9, 8, 9, 7],
            close=[8.5, 9.5, 12, 10, 9, 10, 8],
            swing_length=2,
        )
        highs = [item for item in result["swings"] if item["kind"] == "swing_high"]
        self.assertEqual(len(highs), 1)
        self.assertEqual(highs[0]["index"], 2)
        self.assertEqual(highs[0]["confirmed_at"], 4)

    def test_bullish_structure_break_uses_only_confirmed_level(self):
        result = analyze_market_structure(
            high=[9, 10, 15, 11, 10, 16],
            low=[8, 9, 10, 9, 8, 12],
            close=[8.5, 9.5, 12, 10, 9, 15.5],
            swing_length=2,
        )
        self.assertTrue(any(
            event["direction"] == "bullish" and event["bar_index"] == 5
            for event in result["events"]
        ))

    def test_equal_lengths_and_ohlc_envelope_are_required(self):
        with self.assertRaisesRegex(ValueError, "equal lengths"):
            analyze_market_structure([10, 11, 12], [9, 10], [9.5, 10.5, 11.5])
        with self.assertRaisesRegex(ValueError, "envelope"):
            analyze_market_structure([10, 11, 12], [9, 10, 11], [9.5, 12, 11.5])

    def test_rejects_non_finite_values(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            analyze_market_structure([10, 11, float("nan")], [9, 10, 11], [9.5, 10.5, 11.5])

    def test_swing_length_bounds(self):
        with self.assertRaisesRegex(ValueError, "swing_length"):
            analyze_market_structure([10, 11, 12], [9, 10, 11], [9.5, 10.5, 11.5], swing_length=0)

    def test_output_is_explicitly_research_only(self):
        result = analyze_market_structure(
            [10, 11, 12], [9, 10, 11], [9.5, 10.5, 11.5], swing_length=1,
        )
        self.assertTrue(result["research_only"])
        self.assertFalse(result["broker_execution"])
        self.assertEqual(result["lookahead_policy"], "confirmed_pivots_only")


if __name__ == "__main__":
    unittest.main()
