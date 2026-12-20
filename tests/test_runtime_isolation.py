"""The task runtime must work without the renderer, experiments or launchers."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import hiphpclib


class RuntimeIsolationTests(unittest.TestCase):
    def test_standalone_import_and_execution(self):
        root = Path(hiphpclib.__file__).resolve().parents[1]
        code = """
import sys
sys.path.insert(0, sys.argv[1])
import hiphpclib
import hiphpclib.mpi
assert hiphpclib.map_tasks(abs, [-3, 5, -1]) == [3, 5, 1]
assert (hiphpclib.include_dir() / 'hiphpclib/runtime.hpp').is_file()
assert not set(sys.modules).intersection({'gfxhpc', 'experiments', 'start'})
assert not set(hiphpclib.__all__).intersection({'optimize', 'dominates', 'front', 'create_meter'})
"""
        with tempfile.TemporaryDirectory() as work:
            subprocess.run(
                [sys.executable, "-B", "-I", "-S", "-c", code, str(root)], cwd=work, check=True
            )
