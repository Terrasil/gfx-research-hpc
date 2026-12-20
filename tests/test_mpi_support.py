"""Optional MPI discovery, including the missing mpiexec case on Windows."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import mpi_support


class PreflightTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.env = {"ProgramFiles": str(self.root), "ProgramW6432": str(self.root), "PATH": ""}
        self.exe = self.root / "Microsoft MPI" / "Bin" / "mpiexec.exe"
        self.exe.parent.mkdir(parents=True)
        self.enterContext(patch.object(mpi_support, "WINDOWS", True))
        self.which = self.enterContext(patch.object(mpi_support.shutil, "which", return_value=None))
        self.run = self.enterContext(patch.object(mpi_support.subprocess, "run"))
        self.run.return_value.returncode = 0
        self.sdk = self.enterContext(patch("tools.msmpi.available", return_value=False))

    def test_no_mpiexec_never_spawns_missing_executable(self):
        missing = mpi_support.probe(self.env)
        self.assertEqual(set(missing), {"launcher", "compiler"})
        self.assertIn("mpiexec", missing["launcher"])
        for call in self.run.call_args_list:
            self.assertEqual(call.args[0][:3], [sys.executable, "-B", "-c"])

    def test_microsoft_mpi_outside_path(self):
        self.exe.touch()
        self.env["MPIEXEC_FLAGS"] = "-localonly"
        self.assertEqual(set(mpi_support.probe(self.env)), {"compiler"})
        self.assertEqual(self.env["MPIEXEC"], str(self.exe))
        self.assertEqual(self.env["MPIEXEC_FLAGS"], "-localonly")

    def test_verified_msmpi_sdk_can_replace_the_wrapper(self):
        self.exe.touch()
        self.sdk.return_value = True
        self.assertEqual(mpi_support.probe(self.env), {})
        self.assertEqual(self.env["GFXHPC_MSMPI_NATIVE"], "1")
        self.env["MPICXX"] = "unknown"
        self.assertIn("compiler", mpi_support.probe(self.env))
        self.assertNotIn("GFXHPC_MSMPI_NATIVE", self.env)

    def test_explicit_override_is_not_replaced_by_msmpi(self):
        self.exe.touch()
        self.env.update(MPIEXEC="missing.exe", MPICXX="missing-cxx.exe")
        self.assertEqual(set(mpi_support.probe(self.env)), {"launcher", "compiler"})
        self.assertEqual(self.env["MPIEXEC"], "missing.exe")
        self.assertEqual(self.env["MPICXX"], "missing-cxx.exe")

    def test_mpi_python_load_failure_does_not_disable_cpp(self):
        self.which.side_effect = lambda name, path: str(self.root / name)
        self.env.update(MPIEXEC="my-launcher", MPICXX="my-compiler")

        def fake(command, **kwargs):
            if "-c" not in command:
                self.assertIn("MPI_Init", (Path(kwargs["cwd"]) / "probe.cpp").read_text())
            return subprocess.CompletedProcess(command, int("mpi4py" in command[-1]))

        self.run.side_effect = fake
        self.assertEqual(set(mpi_support.probe(self.env)), {"python"})
        self.assertEqual(self.env["MPIEXEC"], str(self.root / "my-launcher"))
        self.assertEqual(self.env["MPICXX"], str(self.root / "my-compiler"))

    def test_plain_msvc_and_broken_flags(self):
        self.which.side_effect = lambda name, path: str(self.root / name)
        self.env.update(MPICXX="cl.exe", MPIEXEC_FLAGS='"unclosed')
        self.assertEqual(set(mpi_support.probe(self.env)), {"compiler", "launcher"})

    def test_module_timeout_and_link_failure_are_reported(self):
        self.which.side_effect = lambda name, path: str(self.root / name)
        self.run.side_effect = [
            OSError("compiler unavailable"), subprocess.CompletedProcess([], 0),
            subprocess.TimeoutExpired("numpy", 30), subprocess.CompletedProcess([], 1),
        ]
        self.assertEqual(set(mpi_support.probe(self.env)), {"compiler", "numpy", "shapely"})
