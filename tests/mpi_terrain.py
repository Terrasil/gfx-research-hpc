"""Opt-in MPI integration tests for thermal erosion."""

import importlib.util
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HAS_NUMPY = importlib.util.find_spec("numpy") is not None
if HAS_NUMPY:
    import numpy as np


def launch(size, *args, success=True):
    launcher = os.environ.get("MPIEXEC", "mpiexec")
    flags = shlex.split(os.environ.get("MPIEXEC_FLAGS", ""))
    command = [sys.executable, "-m", "experiments.terrain", "--steps", "12", *args]
    if size:
        command = [launcher, *flags, "-n", str(size), *command, "--mpi"]
    result = subprocess.run(
        command, cwd=ROOT, timeout=60, capture_output=True, text=True, check=False
    )
    if (result.returncode == 0) != success:
        raise AssertionError(f"{command}\n{result.stdout}\n{result.stderr}")
    return json.loads(result.stdout) if success else result.stderr


@unittest.skipUnless(HAS_NUMPY, "Terrain simulation requires NumPy")
class DistributedTerrain(unittest.TestCase):
    def test_uneven_partitions_and_costs(self):
        with tempfile.TemporaryDirectory() as folder:
            reference = Path(folder) / "reference.npy"
            args = ["--height", "11", "--width", "17"]
            launch(0, *args, "--warmup", "0", "--save", reference)
            for size in (1, 2, 3):
                result = launch(size, *args, "--reference", reference)
                self.assertEqual(result["rmse"], 0)
                self.assertEqual(result["max_abs_error"], 0)
                self.assertLess(abs(result["sum_drift"]), 1e-10)
                self.assertEqual(result["halo_payload_bytes"], 2 * (size - 1) * 17 * 8 * 12)
                ranks = result["ranks"]
                self.assertEqual(sum(r["rows"] for r in ranks), 11)
                self.assertAlmostEqual(result["loop_max_s"], max(r["loop_s"] for r in ranks))
                self.assertGreater(result["updates_per_s"], 0)

    def test_single_row_per_rank_with_input_file(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "ramp.npy"
            expected = Path(folder) / "expected.npy"
            output = Path(folder) / "output.npy"
            np.save(source, [[0, 1], [8, 4], [2, 0]])
            args = ["--input", source, "--dtype", "float32"]
            launch(0, *args, "--save", expected)
            result = launch(3, *args, "--save", output, "--reference", expected)
            self.assertEqual(result["rmse"], 0)
            self.assertEqual(result["halo_payload_bytes"], 2 * 2 * 2 * 4 * 12)
            np.testing.assert_array_equal(np.load(output), np.load(expected))

    def test_unavailable_input_fails_without_hanging(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "missing.npy"
            self.assertIn(path.name, launch(2, "--input", path, success=False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
