"""HPC 02. Simulated driver and compiler responses with no hardware requirements."""

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from experiments import devices


class DeviceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.out = self.root / "results with spaces" / "devices.txt"

    def report(self, invoke, compiler=None):
        with (
            patch.object(devices, "WINDOWS", True),
            patch.object(devices, "compiler", return_value=compiler),
            patch.object(devices, "invoke", side_effect=invoke),
            redirect_stdout(io.StringIO()),
        ):
            report = devices.diagnose(self.out)
        self.assertEqual(self.out.read_text(encoding="utf-8"), report)
        self.assertEqual(list(self.out.parent.iterdir()), [self.out])
        self.assertNotIn(str(self.root), report)
        return report

    def test_windows_inventory_and_per_device_verification(self):
        def fake(command, folder, env, seconds=20):
            self.assertEqual(folder.parent, self.out.parent)
            self.assertEqual(Path(env["TEMP"]), folder)
            if "-Command" in command:
                return "OK", json.dumps({
                    "cpu": [{"Name": "Sim CPU", "NumberOfCores": 16,
                             "NumberOfLogicalProcessors": 32}],
                    "gpu": [{"Name": "GPU A", "DriverVersion": "123"},
                            {"Name": "GPU B", "DriverVersion": "456"}],
                })
            if "--runtime" in command:
                return "OK", json.dumps({"devices": ["GPU A", "GPU B"]})
            if "--version" in command:
                return "OK", "HIP version: 7.2.0"
            if "-o" in command:
                self.assertEqual(env["HIP_PLATFORM"], "amd")
                self.assertIn(str(devices.SOURCE), command)
                self.assertIn("hip", command)
                self.assertTrue(devices.SOURCE.is_file())
                Path(command[-1]).touch()
                return "OK", ""
            if "--list" in command:
                return "OK", "0 GPU A PCI 0000:01:00.0\n1 GPU B PCI 0000:02:00.0"
            if command[-1] == "0":
                return "OK", "Verified 131071 AXPY elements"
            self.assertEqual(command[-1], "1")
            return "błąd procesu 1", "C:\\Users\\private\\compiler.exe"

        before = os.environ.get("HIP_PLATFORM")
        text = self.report(fake, self.root / "hipcc.exe")
        self.assertEqual(os.environ.get("HIP_PLATFORM"), before)
        self.assertIn("CPU | Sim CPU | rdzenie 16 | wątki 32", text)
        self.assertIn("Windows GPU | GPU B | sterownik 456", text)
        self.assertIn("HIP runtime [1] | GPU B", text)
        self.assertIn("AXPY HIP [0] | GPU A PCI 0000:01:00.0 | OK", text)
        self.assertIn("AXPY HIP [1] | GPU B PCI 0000:02:00.0 | błąd procesu 1", text)
        self.assertNotIn("private", text)

    def test_runtime_available_without_compiler(self):
        def fake(command, *args):
            if "--runtime" in command:
                return "OK", json.dumps({"devices": ["GPU A"]})
            return "limit 20 s", ""

        text = self.report(fake)
        self.assertIn("Windows CIM | limit 20 s", text)
        self.assertIn("HIP runtime [0] | GPU A", text)
        self.assertIn("AXPY | pominięto z powodu braku hipcc", text)
        self.assertNotIn("AXPY HIP [", text)

    def test_driver_error_and_invalid_inventory_still_write_report(self):
        def fake(command, *args):
            if "--runtime" in command:
                return "OK", json.dumps({"error": 100})
            return "OK", "unexpected driver output"

        text = self.report(fake)
        self.assertIn("inventory | JSONDecodeError", text)
        self.assertIn("hipGetDeviceCount zwrócił kod 100", text)
        self.assertNotIn("unexpected driver output", text)
        self.assertIn("hipcc | nie wykryto kompilatora", text)

    def test_output_must_be_new_text_file(self):
        with self.assertRaises(ValueError):
            devices.diagnose(self.out.with_suffix(".csv"))
        self.out.parent.mkdir()
        self.out.write_text("original", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            devices.diagnose(self.out)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "original")

    def test_timeout_and_path_privacy(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("test", 2)):
            status, details = devices.invoke(["test"], self.root, {}, seconds=2)
        self.assertEqual((status, details), ("limit 2 s", ""))
        self.assertNotIn("private", devices.safe(r"C:\Users\private\app.exe"))
