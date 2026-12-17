import copy
import json
import tempfile
import unittest
from pathlib import Path

from gfxhpc.compare import compare


def candidate(name, milliseconds, joules, feasible=True, pareto=True):
    return {
        "id": name,
        "plan": name,
        "samples": 8,
        "depth": 2,
        "time_ms": milliseconds,
        "energy_j": joules,
        "feasible": feasible,
        "pareto": pareto,
    }


class CompareTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.grid = Path(temporary.name) / "grid"
        self.pilot = Path(temporary.name) / "pilot"
        self.grid.mkdir()
        self.pilot.mkdir()

        self.base = {
            "comparison_key": "test-key",
            "strategy": "grid",
            "scene": "open",
            "algorithm": "path",
            "width": 64,
            "height": 32,
            "max_rmse": 0.1,
            "objectives": ["time_ms", "energy_j"],
            "sources": ["test-counter"],
            "repeats": 3,
            "search_time_s": 4,
            "measured_time_s": 2,
            "measured_energy_j": 80,
            "rows": [
                candidate("a", 10, 4),
                candidate("b", 12, 3),
                candidate("c", 15, 5, pareto=False),
                candidate("d", 3, 1, feasible=False, pareto=False),
            ],
        }
        self.other = copy.deepcopy(self.base)
        self.other.update(
            strategy="pilot",
            search_time_s=3,
            measured_time_s=1,
            measured_energy_j=50,
            rows=[
                candidate("b", 7, 4),
                candidate("c", 4, 6),
                candidate("d", 1, 1, feasible=False, pareto=False),
            ],
        )

    def evaluate(self):
        for directory, data in ((self.grid, self.base), (self.pilot, self.other)):
            (directory / "summary.json").write_text(json.dumps(data), encoding="utf-8")
        result = compare(self.grid, self.pilot)
        json.dumps(result, allow_nan=False)
        return result

    def test_scoring_uses_grid_measurements_for_both_choices(self):
        result = self.evaluate()
        self.assertEqual(result["retained_grid_pareto_ids"], ["b"])
        self.assertEqual(result["pareto_recall_fraction"], 0.5)
        time = result["time_ms"]
        self.assertEqual(time["best_retained_id"], "b")
        self.assertAlmostEqual(time["retained_regret_fraction"], 0.2)
        self.assertEqual(time["selected_id"], "c")
        self.assertEqual(time["selected_value"], 4)
        self.assertEqual(time["selected_grid_value"], 15)
        self.assertEqual(time["selected_regret_fraction"], 0.5)
        self.assertEqual(result["energy_j"]["selected_regret_fraction"], 0)
        costs = result["costs"]
        self.assertEqual(costs["search_time_s"]["alternative_over_grid"], 0.75)
        self.assertEqual(costs["measured_time_s"]["alternative_over_grid"], 0.5)
        self.assertEqual(costs["measured_energy_j"]["alternative_over_grid"], 0.625)

    def test_selected_configuration_fails_quality_threshold_on_grid(self):
        self.other["rows"][-1]["feasible"] = True
        time = self.evaluate()["time_ms"]
        self.assertEqual(time["selected_id"], "d")
        self.assertFalse(time["selected_grid_feasible"])
        self.assertIsNone(time["selected_regret_fraction"])

    def test_no_feasible_choice(self):
        self.other["rows"] = [self.other["rows"][-1]]
        result = self.evaluate()
        self.assertEqual(result["pareto_recall_fraction"], 0)
        self.assertIsNone(result["time_ms"]["best_retained_id"])
        self.assertIsNone(result["time_ms"]["selected_id"])
        self.assertIsNone(result["time_ms"]["retained_regret_fraction"])

    def test_no_grid_front_or_meter(self):
        for data in (self.base, self.other):
            data.update(objectives=["time_ms"], sources=[], measured_energy_j=None)
            for row in data["rows"]:
                row.update(energy_j=None, feasible=False, pareto=False)
        result = self.evaluate()
        self.assertIsNone(result["energy_j"])
        self.assertIsNone(result["costs"]["measured_energy_j"]["alternative_over_grid"])
        self.assertIsNone(result["pareto_recall_fraction"])
        self.assertIsNone(result["time_ms"]["best_grid_id"])

    def test_incompatible_inputs(self):
        for field in ("comparison_key", "scene", "sources"):
            with self.subTest(field=field):
                self.other[field] = "changed"
                with self.assertRaisesRegex(ValueError, field):
                    self.evaluate()
                self.other[field] = self.base[field]
        self.base["strategy"] = "random"
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.evaluate()

    def test_invalid_candidates(self):
        row = self.other["rows"][0]
        for field, value in (
            ("id", "unknown"),
            ("id", "c"),
            ("plan", "new"),
            ("samples", 4),
            ("depth", 3),
            ("energy_j", None),
            ("time_ms", 0),
        ):
            with self.subTest(field=field, value=value):
                original = row[field]
                row[field] = value
                with self.assertRaises(ValueError):
                    self.evaluate()
                row[field] = original


if __name__ == "__main__":
    unittest.main()
