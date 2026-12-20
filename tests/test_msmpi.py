"""Simulate Windows SDK and compiler discovery without installing Visual Studio."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import msmpi


class MicrosoftMPITests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.base = self.root / "Program Files (x86)"
        self.sdk = self.base / "Microsoft SDKs" / "MPI"
        self.header = self.sdk / "Include" / "mpi.h"
        self.lib = self.sdk / "Lib" / "x64" / "msmpi.lib"
        self.env = {"ProgramFiles(x86)": str(self.base), "INCLUDE": "inc", "LIB": "lib"}
        self.enterContext(patch.object(msmpi, "WINDOWS", True))
        self.which = self.enterContext(patch.object(msmpi.shutil, "which", return_value="cl.exe"))
        self.run = self.enterContext(patch.object(msmpi.subprocess, "run"))

    def create(self, *files):
        for file in files:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()

    def compiler(self, args, **kwargs):
        self.assertEqual(args[0], "cl.exe")
        binary = Path(next(x[3:] for x in args if x.startswith("/Fe")))
        self.assertEqual(binary.parent, kwargs["cwd"])
        binary.touch()
        return subprocess.CompletedProcess(args, 0)

    def test_missing_sdk_or_non_windows_stops_early(self):
        self.assertFalse(msmpi.available(self.env))
        self.create(self.header, self.lib)
        with patch.object(msmpi, "WINDOWS", False):
            self.assertFalse(msmpi.available(self.env))
        self.run.assert_not_called()

    def test_probe_links_in_temporary_directory(self):
        self.create(self.header, self.lib)
        self.run.side_effect = self.compiler
        self.assertTrue(msmpi.available(self.env))
        args = self.run.call_args.args[0]
        self.assertIn(str(self.lib), args)
        self.assertIn("/std:c++17", args)
        self.assertFalse(self.run.call_args.kwargs["cwd"].exists())

    def test_failure_and_timeout(self):
        self.create(self.header, self.lib)
        self.run.side_effect = [subprocess.CalledProcessError(2, "cl"), subprocess.TimeoutExpired("cl", 60)]
        self.assertFalse(msmpi.available(self.env))
        self.assertFalse(msmpi.available(self.env))

    def test_explicit_sdk_and_shadow_flags(self):
        self.create(self.header, self.lib)
        self.run.side_effect = self.compiler
        env = {"MSMPI_INC": str(self.header.parent), "MSMPI_LIB64": str(self.lib.parent),
               "INCLUDE": "inc", "LIB": "lib"}
        with patch.object(msmpi, "os") as system:
            system.environ = env
            msmpi.build(self.root / "main.cpp", self.root / "shadow.exe",
                        include=self.root, standard=20)
        args = self.run.call_args.args[0]
        for arg in ("/std:c++20", "/STACK:8388608", "/DNOMINMAX", "/fp:precise",
                    "/MACHINE:X64", "/I" + str(self.root), str(self.lib)):
            self.assertIn(arg, args)

    def test_automatic_vs_setup_preserves_parent_environment(self):
        locate = self.base / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
        vs = self.root / "Visual Studio"
        setup = vs / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
        self.create(self.header, self.lib, locate, setup)
        self.which.side_effect = [None, "cl.exe"]
        env = {"ProgramFiles(x86)": str(self.base)}
        original = dict(env)

        def fake(args, **kwargs):
            if args[0] == str(locate):
                return subprocess.CompletedProcess(args, 0, stdout=str(vs).encode("utf-8-sig"))
            if args[0].endswith("cmd.exe"):
                self.assertEqual(kwargs["cwd"], setup.parent)
                result = "Path=Tools\r\nLIB=lib\r\nINCLUDE=inc\r\n".encode("utf-16-le")
                return subprocess.CompletedProcess(args, 0, stdout=result)
            self.assertEqual(kwargs["env"]["PATH"], "Tools")
            return self.compiler(args, **kwargs)

        self.run.side_effect = fake
        self.assertTrue(msmpi.available(env))
        self.assertEqual(env, original)
