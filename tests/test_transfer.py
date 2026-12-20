"""Regression tests for the frozen camera transfer protocol."""

import csv
import json
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from experiments import stop_probe, transfer


class TransferTests(unittest.TestCase):
    def test_profile_is_disjoint_and_frozen(self):
        p = transfer.protocol()
        self.assertEqual(p["seeds"], (86131, 91639, 108517, 115633))
        self.assertEqual(p["refs"], (148691, 156179))
        self.assertEqual((p["warm"], p["order"]), (190069, 65497))
        self.assertEqual((p["threads"], p["repeats"], p["ref_spp"]), (8, 3, 256))
        self.assertEqual(p["resolution"], [64, 36])
        self.assertEqual(p["nearest_spp"], {"peron-035": 16, "peron-110": 10, "bistro-030": 8})
        self.assertFalse(set(p["seeds"]) & set(stop_probe.SEEDS + p["refs"]))
        self.assertEqual(len(stop_probe.METHODS), 12)

    def test_end_to_end_and_invalid_data(self):
        # Exercise the actual sampling loop without requiring geometry or a native executable.
        with TemporaryDirectory() as work:
            folder = Path(work) / "transfer"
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
                transfer.run(folder)

            def read(name):
                with (folder / name).open(encoding="utf-8", newline="") as stream:
                    return list(csv.DictReader(stream))

            self.assertEqual(len(read("data/raw.csv")), 180)
            self.assertEqual(len(read("data/paired.csv")), 60)
            self.assertEqual(len(read("comparison.csv")), 6)
            self.assertEqual(len(read("nearest.csv")), 12)
            self.assertEqual(len(stop_probe.METHODS), 12)
            self.assertNotIn("peron-035", stop_probe.VIEWS)
            manifest = json.loads((folder / "data/manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["order_seed"], 65497)

            rows = read("data/paired.csv")
            random.Random(17).shuffle(rows)
            for row in rows:
                row["ms"] = row["spp"]
            # The replay must retain this failed choice rather than selecting a better one.
            one = next(row for row in rows if row["view"] == "bistro-030" and row["spp"] == "8")
            one.update(rmse="0.15", passed="False")
            report, nearest = transfer.compare(rows)
            self.assertEqual([r["spp"] for r in nearest], [16] * 4 + [10] * 4 + [8] * 4)
            self.assertEqual(report[-1]["passed"], 11)
            self.assertAlmostEqual(report[-1]["mean_ms"], 34 / 3)
            self.assertAlmostEqual(report[-1]["saved_vs_16_pct"], 100 * (1 - 34 / 48))
            for invalid in [rows[:-1], [*rows, rows[0]], [dict(rows[0], ms="nan"), *rows[1:]]]:
                with self.assertRaises(ValueError):
                    transfer.compare(invalid)
            image = folder / "data/linear/peron-035/86131-gate.rgb32f"
            image.write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "Corrupted image"):
                transfer.audit(folder / "data")
            with self.assertRaises(FileExistsError):
                transfer.run(folder)
