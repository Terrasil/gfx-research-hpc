"""Opt-in MPI integration tests. Run from the project root after building CPU."""

import csv
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = os.environ.get("MPIEXEC", "mpiexec")
FLAGS = shlex.split(os.environ.get("MPIEXEC_FLAGS", ""))


def launch(size, *args, cwd=ROOT, success=True):
    command = [LAUNCHER, *FLAGS, "-n", str(size), sys.executable, "-m", "gfxhpc.mpi", *args]
    completed = subprocess.run(
        command, cwd=cwd, capture_output=True, text=True, timeout=90, check=False
    )
    if (completed.returncode == 0) != success:
        raise AssertionError(f"{command}\n{completed.stdout}\n{completed.stderr}")
    return completed.stdout if success else completed.stderr


class MPIIntegrationTests(unittest.TestCase):
    def test_custom_path_tracing_matches_local_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            scene = root / "scene.toml"
            scene.write_text(
                """
[camera]
eye = [0, 1, 4]
target = [0, 1, 0]
fov = 40
[ground]
albedo = [0.7, 0.7, 0.7]
[[spheres]]
center = [0, 1, 0]
radius = 1
albedo = [0.1, 0.4, 0.8]
""",
                encoding="utf-8",
            )
            local = root / "local.rgb32f"
            distributed = root / "mpi.rgb32f"
            args = ["render", str(scene), "--width", "23", "--height", "13", "--samples", "8"]
            subprocess.run(
                [sys.executable, "-m", "gfxhpc", *args, "--out", str(local)],
                cwd=ROOT,
                check=True,
                capture_output=True,
                timeout=30,
            )
            report = json.loads(launch(2, *args, "--out", str(distributed)))
            self.assertEqual(report["row_counts"], {"r0/cpu:0": 7, "r1/cpu:0": 6})
            self.assertEqual(local.stat().st_size, 23 * 13 * 12)
            self.assertEqual(distributed.read_bytes(), local.read_bytes())

    def test_cpu_assembly(self):
        for size, name in ((2, "mpi"), (3, "mpi3")):
            data = json.loads(launch(size, "verify", f"configs/{name}.toml"))
            self.assertTrue(data["passed"])
            self.assertEqual(data["cluster"]["size"], size)
            for row in data["plans"]:
                self.assertTrue(row["bitwise_match"] and row["sparse_bitwise_match"])

    def test_batched_search(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = (ROOT / "configs/mpi.toml").read_text(encoding="utf-8")
            profile = root / "batch.toml"
            profile.write_text(config.replace("batch = 1", "batch = 2"), encoding="utf-8")
            output = root / "results"
            launch(2, "run", str(profile), "--strategy", "pilot", "--out", str(output))
            with (output / "trials.csv").open(encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual({row["phase"] for row in rows}, {"pilot", "full"})
            for row in rows:
                counts = json.loads(row["row_counts"])
                self.assertEqual(sum(counts.values()), int(row["rows"]))
                self.assertEqual(int(row["remote_bytes"]), counts.get("r1/cpu:0", 0) * 156 * 12)
                self.assertAlmostEqual(float(row["time_ms"]) * 2, float(row["batch_ms"]))
                self.assertGreaterEqual(float(row["time_ms"]), float(row["collect_ms"]))
                self.assertEqual(row["energy_j"], "")

    def test_bad_launch_is_rejected(self):
        message = launch(2, "verify", "configs/mpi3.toml", success=False)
        self.assertIn("Expected 3 MPI ranks", message)

    def test_missing_peer_worker_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            text = (ROOT / "configs/mpi.toml").read_text(encoding="utf-8")
            text = text.replace(
                'rank = 1, backend = "cpu", threads = 2',
                'rank = 1, backend = "amd", index = 999, block = 64',
            )
            profile = Path(folder) / "missing.toml"
            profile.write_text(text, encoding="utf-8")
            message = launch(2, "verify", str(profile), success=False)
            self.assertIn("rank 1", message)


if __name__ == "__main__":
    if not shutil.which(LAUNCHER):
        sys.exit("Install MPI and mpi4py first")
    unittest.main(verbosity=2)
