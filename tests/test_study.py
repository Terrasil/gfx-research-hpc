import csv
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path

from gfxhpc.build import ROOT
from gfxhpc.config import load_config
from gfxhpc.study import study


class StudyTests(unittest.TestCase):
    def test_paired_search_records(self):
        config = load_config(ROOT / "configs/demo.toml")
        config = replace(
            config,
            workload=replace(config.workload, width=23, height=19, reference_samples=33),
            measurement=replace(config.measurement, repeats=1),
            search=replace(config.search, pilot_rows=4, pilot_repeats=1),
        )
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            target = Path(tmp) / "study"
            with self.assertRaises(ValueError):
                study(config, "corridor", [5], target)
            study(config, "open", [5, 6], target)
            with (target / "comparisons.csv").open(encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
                self.assertEqual(len(rows), 6)
                self.assertEqual({row["strategy"] for row in rows}, {"random", "transfer", "pilot"})
            with (target / "medians.csv").open(encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
                self.assertEqual(len(rows), 3)
                for row in rows:
                    self.assertEqual(row["replications"], "2")
                    self.assertEqual(row["n_ratio_measured_energy_j"], "0")
