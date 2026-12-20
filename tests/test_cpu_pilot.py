import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from experiments import cpu_pilot, stop_probe
from gfxhpc.records import write_csv, write_json


class CpuPilotTests(unittest.TestCase):
    def test_profile(self):
        self.assertEqual([cpu_pilot.thread_count(n) for n in (None, 4, 32)], [1, 4, 8])
        args = cpu_pilot.probe_arguments(Path("test output"), 4)
        self.assertEqual(args[0], "experiments.stop_probe")
        for flag, value in (("--repeats", "3"), ("--threads", "4"), ("--ref-spp", "256")):
            self.assertEqual(args[args.index(flag) + 1], value)
        with patch.object(cpu_pilot, "select") as select:
            cpu_pilot.check_models()
            select.assert_called_once_with(("subway-platform", "bistro-interior"))

    def test_audit_and_reject_modified_pixels(self):
        with TemporaryDirectory() as work:
            folder = Path(work)
            pixel = bytes(12)
            digest = hashlib.sha256(pixel).hexdigest()
            views, rows = {}, []
            for view in cpu_pilot.VIEWS:
                images = folder / "linear" / view
                images.mkdir(parents=True)
                views[view] = {"reference_sha256": [digest, digest]}
                for seed in stop_probe.REFS:
                    (images / f"ref-{seed}.rgb32f").write_bytes(pixel)
                for seed in stop_probe.SEEDS:
                    for method in stop_probe.METHODS:
                        image = images / f"{seed}-{method}.rgb32f"
                        image.write_bytes(pixel)
                        for repeat in range(1, cpu_pilot.REPEATS + 1):
                            rows.append(dict(
                                view=view, seed=seed, method=method, repeat=repeat,
                                sha256=digest, energy_j=None, ms=1.0, spp=4,
                                rmse=0.0, passed=True, prediction=0.0,
                            ))
            write_json(folder / "manifest.json", dict(
                status="complete", views=views, methods=stop_probe.METHODS,
                seeds=stop_probe.SEEDS, refs=stop_probe.REFS, limit=stop_probe.LIMIT,
                repeats=cpu_pilot.REPEATS, worker={}, code={},
            ))
            pairs = stop_probe.aggregate(rows, cpu_pilot.REPEATS)
            write_csv(folder / "raw.csv", rows)
            write_csv(folder / "paired.csv", pairs)
            write_csv(folder / "summary.csv", stop_probe.summarize(pairs))
            self.assertIn("432", cpu_pilot.verify(folder))
            meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["pilot_id"], "HPC-01-CPU")
            self.assertIn("experiments/cpu_pilot.py", meta["code"])
            image.write_bytes(b"corrupted")
            with self.assertRaisesRegex(ValueError, "skrót"):
                cpu_pilot.verify(folder)
