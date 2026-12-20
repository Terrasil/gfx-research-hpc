import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hiphpclib.native import build_command, compile_backend, include_dir

SOURCE = Path(__file__).resolve().parent / "fixtures" / "axpy.cpp"


class NativeTests(unittest.TestCase):
    @patch.dict(os.environ, {"CXX": "g++"})
    def test_header_and_target_flags(self):
        self.assertTrue((include_dir() / "hiphpclib/runtime.hpp").is_file())
        cases = (
            ("cpu", None, ("-ffp-contract=off", "-pthread", "c++")),
            ("amd", "gfx1100", ("hipcc", "-ffp-contract=off", "hip", "--offload-arch=gfx1100")),
            ("nvidia", "sm_86", ("hipcc", "--fmad=false", "cu", "-arch=sm_86")),
            ("cuda", "sm_86", ("nvcc", "-DHIPHPCLIB_CUDA", "--fmad=false", "cu", "-arch=sm_86")),
        )
        for backend, arch, flags in cases:
            with self.subTest(backend=backend):
                command = build_command(SOURCE, Path("output"), backend, arch)
                for flag in flags:
                    self.assertIn(flag, command)
                self.assertIn(str(include_dir()), command)
                self.assertEqual(command[-3:], [str(SOURCE), "-o", "output"])

    @patch.dict(os.environ, {"CXX": "cl.exe"})
    def test_msvc_object_and_executable_use_output_directory(self):
        target = Path("external build") / "worker.exe"
        args = build_command(SOURCE, target, "cpu")
        self.assertIn("/Fo" + str(target) + ".obj", args)
        self.assertIn("/Fe" + str(target), args)
        self.assertIn("/std:c++17", args)

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            compile_backend(SOURCE, SOURCE, "cpu")
        for backend, arch in (("bad", None), ("cpu", "sm_86"), ("cuda", "a b")):
            with self.assertRaises(ValueError):
                build_command(SOURCE, Path("output"), backend, arch)
        with self.assertRaises(FileNotFoundError):
            compile_backend(SOURCE.with_suffix(".missing"), Path("output"), "cpu")

    def test_hip_selection_is_local_to_compiler(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            with patch.dict(os.environ, {"HIP_PLATFORM": "old"}), patch("subprocess.run") as run:
                for target in ("amd", "nvidia"):
                    command = compile_backend(SOURCE, output, target)
                    self.assertEqual(run.call_args.args[0], command)
                    self.assertEqual(run.call_args.kwargs["env"]["HIP_PLATFORM"], target)
                    self.assertEqual(os.environ["HIP_PLATFORM"], "old")
                    self.assertTrue(run.call_args.kwargs["check"])

    @unittest.skipUnless(shutil.which(os.environ.get("CXX", "g++")), "Needs a C++17 compiler")
    def test_axpy_on_cpu(self):
        with tempfile.TemporaryDirectory() as directory:
            name = "axpy.exe" if os.name == "nt" else "axpy"
            output = Path(directory) / "new folder" / name
            compile_backend(SOURCE, output, "cpu")
            for arg, expected in (("--list", "0 CPU"), ("0", "Verified 131071 AXPY elements")):
                result = subprocess.run(
                    [str(output), arg], capture_output=True, text=True, check=True
                )
                self.assertEqual(result.stdout.strip(), expected)
