import csv
import hashlib
import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from hiphpclib.energy import Counter, Meter

from gfxhpc.build import ROOT, binary
from gfxhpc.calibrate import weights
from gfxhpc.compare import compare
from gfxhpc.config import Candidate, Device, Plan, load_config
from gfxhpc.experiment import run
from gfxhpc.images import rmse, select_rows
from gfxhpc.search import front, mark_pareto, pilot_positions, shortlist
from gfxhpc.verify import verify
from gfxhpc.workers import Pool, partition

DEMO = ROOT / "configs/demo.toml"


class DesignTests(unittest.TestCase):
    def test_strata(self):
        rows = pilot_positions(101, 13, 7)
        self.assertEqual(rows, pilot_positions(101, 13, 7))
        self.assertEqual(len(set(rows)), 13)
        for i, y in enumerate(rows):
            self.assertLessEqual(i * 101 // 13, y)
            self.assertLess(y, (i + 1) * 101 // 13)

    def test_shares(self):
        devices = (Device("cpu", 0, 4, 1), Device("amd", 0, 64, 4), Device("cuda", 0, 128, 2))
        groups = partition(77, devices)
        self.assertEqual([len(group) for group in groups], [11, 44, 22])
        self.assertEqual(sorted(sum(groups, [])), list(range(77)))
        with self.assertRaises(ValueError):
            partition(2, devices)

    def test_calibration(self):
        self.assertEqual(weights({"a": 8, "b": 2}, 10), {"a": 2, "b": 8})
        self.assertEqual(weights({"a": 1, "b": 900, "c": 900}, 7), {"a": 5, "b": 1, "c": 1})

    def test_pareto_with_ties(self):
        points = [
            {"time_ms": t, "rmse": e, "feasible": e <= 2, "pareto": False}
            for t, e in [(1, 3), (2, 2), (2, 2), (3, 1), (3, 2)]
        ]
        mark_pareto(points, ("time_ms", "rmse"))
        self.assertEqual([p["pareto"] for p in points], [False, True, True, True, False])
        self.assertEqual(front(points, ("time_ms",)), points[:1])

    def test_select_endpoints_and_fallback(self):
        options = replace(load_config(DEMO).search, keep=2)
        points = [
            {"id": str(t), "time_ms": t, "rmse": 5 - t, "feasible": True} for t in (1, 2, 3, 4)
        ]
        self.assertEqual(shortlist(points, options), ["1", "4"])
        for point in points:
            point["feasible"] = False
        self.assertEqual(shortlist(points, options), ["4", "3"])

    def test_rmse(self):
        pixels = struct.pack("<6f", 0, 1, 1, 1, 0, 1)
        self.assertAlmostEqual(rmse(pixels, bytes(24)), (4 / 6) ** 0.5)
        self.assertEqual(select_rows(pixels, 1, [1]), pixels[12:])
        with self.assertRaises(ValueError):
            rmse(pixels, bytes(12))
        with self.assertRaises(ValueError):
            rmse(struct.pack("<3f", 1, 2, float("nan")), pixels[:12])

    def test_invalid_settings(self):
        data = DEMO.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            for before, after in (
                ("warmup = 1", "warmup = true"),
                ("batch = 1", "batchh = 1"),
                ("threads = 4", "threads = 0"),
                ("reference_seed = 9086", "reference_seed = 514"),
                ('["time_ms", "rmse"]', '["energy_j"]'),
                ("[1, 3]", "[1, 1]"),
            ):
                path.write_text(data.replace(before, after), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_config(path)

    def test_supplied_configs(self):
        for path in (ROOT / "configs").glob("*.toml"):
            config = load_config(path)
            for plan in config.plans:
                partition(config.search.pilot_rows, plan.devices)
                partition(config.workload.height, plan.devices)


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        config = load_config(DEMO)
        self.config = replace(
            config,
            workload=replace(
                config.workload,
                width=37,
                height=23,
                samples=(1, 3),
                depths=(1, 2),
                reference_samples=16,
                reference_depth=4,
            ),
            measurement=replace(config.measurement, repeats=2, batch=2, save_linear=True),
            search=replace(config.search, max_rmse=1.0, pilot_rows=7, keep=3),
        )

    def test_cpu_sparse_reference_and_repeats(self):
        result = verify(self.config, True, 0.0)
        self.assertTrue(result["passed"])
        self.assertGreater(result["reference_pair_rmse"], 0)
        self.assertGreater(result["deeper_reference_rmse"], 0)

    def test_two_cpu_processes_reassemble_irregular_shards(self):
        # Exercise the multi-process transport without pretending to test GPU silicon.
        cpu = Device("cpu", 0, 1, 1)
        second = Device("testcpu", 0, 2, 3)
        one = Plan("one", (cpu,))
        both = Plan("both", (cpu, second))
        work = self.config.workload
        for rows in (list(range(23)), [0, 1, 5, 6, 11, 18, 19, 22]):
            with patch("gfxhpc.workers.binary", return_value=binary("cpu")), Pool() as pool:
                pool.open((one, both))
                images = []
                for plan in (one, both):
                    pool.prepare(work, Candidate("probe", 4, 3, plan), rows, work.seed)
                    pool.render(2)
                    images.append(pool.image())
                self.assertEqual(images[0], images[1])

    def test_grid_pilot_random_and_transfer(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            root = Path(tmp)
            grid = run(self.config, root / "grid")
            self.assertEqual(len(grid["rows"]), 8)
            self.assertIsNone(grid["measured_energy_j"])
            for candidate in grid["rows"]:
                path = root / "grid" / "images" / (candidate["id"] + ".rgb32f")
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), candidate["sha256"])
            with self.assertRaises(FileExistsError):
                run(self.config, root / "grid")
            prior = replace(self.config, workload=replace(self.config.workload, scene="open"))
            run(prior, root / "source")
            for strategy in ("pilot", "random", "transfer"):
                settings = replace(
                    self.config, search=replace(self.config.search, strategy=strategy)
                )
                source = root / "source" if strategy == "transfer" else None
                summary = run(settings, root / strategy, source)
                self.assertEqual(len(summary["rows"]), 3)
                decision = compare(root / "grid", root / strategy)
                self.assertGreaterEqual(decision["time_ms"]["retained_regret_fraction"], 0)
                data = json.loads((root / strategy / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(data["status"], "complete")
                self.assertEqual(len(data["selected"]), 3)
            with (root / "pilot/trials.csv").open(encoding="utf-8") as stream:
                trials = list(csv.DictReader(stream))
                self.assertEqual(len(trials), 8 * 2 + 3 * 2)
            with self.assertRaises(ValueError):
                run(settings, root / "leak", root / "grid")

    def test_energy_units_and_batch_normalization(self):
        sequence = iter(range(10000))
        sensor = Counter("fake", "test", lambda: next(sequence), 0.5)
        settings = replace(
            self.config,
            measurement=replace(self.config.measurement, sources=("test",)),
            search=replace(self.config.search, objectives=("time_ms", "energy_j", "rmse")),
        )
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            with patch("gfxhpc.workers.create_meter", return_value=Meter({"test": sensor})):
                summary = run(settings, Path(tmp) / "metered")
                self.assertEqual(summary["measured_energy_j"], 8 * 2 * 0.5)
                for row in summary["rows"]:
                    self.assertEqual(row["energy_j"], 0.25)


if __name__ == "__main__":
    unittest.main()
