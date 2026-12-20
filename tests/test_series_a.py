"""Regression tests for the original CPU calibration protocol."""

import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from experiments import series_a, stop_probe


class SeriesATests(unittest.TestCase):
    def test_original_profile(self):
        p = series_a.PROFILE
        self.assertEqual(list(p.views), [
            "platform-control", "platform-moved", "bistro-moved", "emerald-moved"
        ])
        self.assertEqual(p.views, {key: stop_probe.VIEWS[key] for key in p.views})
        self.assertEqual(p.methods, (
            "fixed-4", "fixed-8", "fixed-10", "fixed-12", "fixed-16", "reuse", "reuse20", "gate"
        ))
        self.assertEqual(p.seeds, (42611, 42727, 42923, 43237, 43457, 43597, 43753, 43933))
        self.assertEqual((p.refs, p.warm, p.order), ((9901201, 9913457), 753019, 926457))
        self.assertEqual((stop_probe.LIMIT, stop_probe.FACTOR), (0.14, 0.7))

    def test_full_schedule_and_budget_rule(self):
        with TemporaryDirectory() as work:
            folder = Path(work) / "series_a"
            scene = SimpleNamespace(sha256="camera", mesh=SimpleNamespace(sha256="mesh"))
            with (
                patch.object(stop_probe, "Pool") as pool,
                patch.object(stop_probe, "Renderer") as renderer,
                patch.object(stop_probe, "load_view"),
                patch.object(stop_probe, "moved", return_value=scene),
                patch("builtins.print"),
            ):
                pool.return_value.__enter__.return_value.inventory = {}
                renderer.return_value.render.return_value = bytes(12)
                series_a.run(folder)
            meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual([meta[k] for k in ("width", "height", "repeats", "ref_spp", "depth", "ref_depth")],
                             [64, 36, 3, 256, 3, 6])
            self.assertIn("tuning=7", meta["device"])
            self.assertIn("backend='cpu'", meta["device"])
            self.assertEqual(len(stop_probe.METHODS), 12)
            with (folder / "raw.csv").open(encoding="utf-8", newline="") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(len(rows), 768)
            self.assertEqual([r["method"] for r in rows[:2]], ["fixed-4", "fixed-16"])
            with (folder / "paired.csv").open(encoding="utf-8", newline="") as file:
                pairs = list(csv.DictReader(file))
            self.assertEqual(len(pairs), 256)
            expected = dict(zip(series_a.PROFILE.views, (16, 10, 8, 4)))
            for row in pairs:
                if int(row["spp"]) < expected[row["view"]] and row["seed"] == "43933":
                    row.update(rmse="0.15", passed="False")
            self.assertEqual(series_a.budgets(pairs), expected)
            for row in pairs:
                if row["view"] == "platform-control":
                    row.update(rmse="0.15", passed="False")
            self.assertIsNone(series_a.budgets(pairs)["platform-control"])
            for invalid in [pairs[:-1], [*pairs, pairs[0]], [dict(pairs[0], rmse="nan"), *pairs[1:]]]:
                with self.assertRaises(ValueError):
                    series_a.budgets(invalid)
            with self.assertRaises(FileExistsError):
                series_a.run(folder)
