import unittest

from experiments.overview import summarize


def observation(draw, **changes):
    values = {
        "seed": "514",
        "algorithm": "path",
        "target": "subway-train",
        "source": "subway-platform",
        "split": "within",
        "policy": "checked-transfer",
        "draw": str(draw),
        "status": "pass",
        "relative_regret": "0.5",
        "test_time_ms": "10",
        "cost_ms": "20",
        "censored": "False",
        "accepted_transfer": "False",
    }
    return {**values, **changes}


class OverviewTests(unittest.TestCase):
    def test_denominator_includes_failures_and_no_selection(self):
        rows = [
            observation(0, accepted_transfer="True"),
            observation(1, status="no_selection", censored="True"),
            observation(2, status="quality_failure"),
        ]
        (report,) = summarize(rows, "time_ms")
        self.assertEqual(report["decisions"], 3)
        self.assertEqual(report["sources"], 1)
        for key in ("pass", "quality_failure", "no_selection", "accepted_transfer", "censored"):
            self.assertEqual(report[key], 1)
        self.assertEqual(report["pass_median_search_plus_one_time_ms"], 30)

    def test_censoring_is_not_a_free_observation(self):
        rows = [observation(0), observation(1, censored="True", cost_ms="")]
        (report,) = summarize(rows, "time_ms")
        self.assertIsNone(report["pass_median_search_plus_one_time_ms"])

    def test_separate_targets_and_reject_duplicates(self):
        self.assertEqual(len(summarize([observation(0), observation(0, seed="515")], "time_ms")), 2)
        with self.assertRaises(ValueError):
            summarize([observation(0), observation(0)], "time_ms")
