"""The audit works directly on raw, little-endian RGB float values."""

import hashlib
import json
import math
import struct
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.audit import audit


class AuditTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.a = self.frame("a", [1] * 9)
        self.b = self.frame("b", [3] * 9)
        self.deep = self.frame("deep", [1.5] * 9)
        self.c = self.frame("candidate", [2] * 8 + [5])

    def frame(self, name, values):
        path = self.root / f"{name}.rgb32f"
        path.write_bytes(b"".join(struct.pack("<3f", value, value, value) for value in values))
        return path

    def test_exact_metrics_and_truncated_edge_tile(self):
        report = audit(self.c, self.a, self.b, width=3, height=3, deep=self.deep, tile=2)
        self.assertEqual(report["rmse"], 1.0)
        self.assertEqual(report["reference_pair_rmse"], 2.0)
        self.assertEqual(report["reference_noise_rmse"], 1.0)
        self.assertEqual(report["depth_shift_rmse"], 0.5)
        self.assertEqual(report["worst_tile"], dict(x=2, y=2, width=1, height=1, rmse=3.0))
        self.assertEqual(
            report["sha256"]["candidate"], hashlib.sha256(self.c.read_bytes()).hexdigest()
        )

    def test_all_channels_count_without_clamping(self):
        self.c.write_bytes(struct.pack("<3f", 5, 2, 2) * 9)
        report = audit(self.c, self.a, self.b, width=3, height=3)
        self.assertAlmostEqual(report["rmse"], math.sqrt(3))
        self.assertAlmostEqual(report["worst_tile"]["rmse"], report["rmse"])
        self.assertIsNone(report["depth_shift_rmse"])

    def test_wrong_dimensions_and_length(self):
        for width, height, tile in [(0, 3, 2), (3, 3, 0), (3, 2, 2), (3, 4, 2), (3, True, 2)]:
            with self.subTest(width=width, height=height, tile=tile), self.assertRaises(ValueError):
                audit(self.c, self.a, self.b, width=width, height=height, tile=tile)

    def test_invalid_floats(self):
        for value in [math.nan, math.inf, -math.inf]:
            broken = self.frame("broken", [0] * 8 + [value])
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "non-finite"):
                audit(self.c, self.a, self.b, width=3, height=3, deep=broken)

    def test_duplicate_references_and_reused_candidate(self):
        copy = self.frame("copy", [3] * 9)
        for args in [(self.c, self.b, copy), (self.a, self.a, self.b)]:
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                audit(*args, width=3, height=3)

    def test_command_preserves_previous_report(self):
        output = self.root / "audit.json"
        command = [
            sys.executable,
            "-m",
            "tools.audit",
            self.c,
            self.a,
            self.b,
            "--width",
            "3",
            "--height",
            "3",
            "--out",
            output,
        ]
        root = Path(__file__).resolve().parents[1]
        subprocess.run(command, cwd=root, check=True)
        self.assertEqual(json.loads(output.read_text())["rmse"], 1.0)
        retry = subprocess.run(command, cwd=root, capture_output=True)
        self.assertNotEqual(retry.returncode, 0)
