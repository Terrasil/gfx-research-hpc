"""Public appendix commands must work independently of Windows shortcuts."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import research


class ResearchTests(unittest.TestCase):
    def test_inventory_runs_from_another_directory(self):
        with tempfile.TemporaryDirectory() as work:
            result = subprocess.run(
                [sys.executable, "-B", str(research.PROJECT / "research.py"), "list"],
                cwd=work, text=True, capture_output=True, encoding="utf-8",
                env={**os.environ, "PYTHONUTF8": "1"}, check=True,
            )
            self.assertEqual(list(Path(work).iterdir()), [])
            self.assertEqual([line.split()[0] for line in result.stdout.splitlines()],
                             list(research.COMMANDS))

    def test_groups(self):
        for name, commands in research.GROUPS.items():
            self.assertIn(name, research.COMMANDS)
            self.assertTrue(set(commands) <= research.COMMANDS.keys())
            self.assertEqual(len(commands), len(set(commands)))
            self.assertFalse(set(commands) & research.GROUPS.keys())
        self.assertTrue(set(research.GROUPS["local"]) <= set(research.GROUPS["all"]))
        self.assertLess(research.GROUPS["start"].index("tests"), research.GROUPS["start"].index("hpc01"))

    def test_model_manifests(self):
        def read(name):
            return json.loads((research.PROJECT / "configs" / (name + "-inputs.json")).read_text())
        small, full = read("pilot"), read("all")
        self.assertTrue(small.items() < full.items())
        self.assertEqual(len([s for s in full if s.endswith(".bin")]), 5)
        for key, digest in full.items():
            self.assertFalse(Path(key).is_absolute())
            self.assertNotIn("..", Path(key).parts)
            self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_missing_models_is_an_error(self):
        with tempfile.TemporaryDirectory() as empty, patch.object(research, "ASSETS", Path(empty)):
            with self.assertRaises(FileNotFoundError):
                research.check_models()

    def test_device_diagnostics_do_not_start_cpu_measurements(self):
        import io
        with patch.object(research, "call") as call:
            report = research.execute("hpc02", {}, io.StringIO(), "test", None)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(call.call_args.args[0][-3:], ["experiments.devices", "--out", str(report)])
        self.assertEqual(report.name, "URZADZENIA-test.txt")
