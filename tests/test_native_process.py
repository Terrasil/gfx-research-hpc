"""Integration with a small child process independent of the rendering protocol."""

import sys
import unittest

from hiphpclib import NativeProcess


class NativeProcessTests(unittest.TestCase):
    def test_roundtrip_and_shutdown(self):
        child = (
            "import sys\n"
            "for line in sys.stdin.buffer:\n"
            "    if line == b'stop\\n': sys.exit(0)\n"
            "    sys.stdout.buffer.write(line.upper())\n"
            "sys.exit(1)\n"
        )
        with NativeProcess([sys.executable, "-u", "-c", child], shutdown=b"stop\n") as proc:
            proc.input.write(b"data\x00\n")
            proc.input.flush()
            self.assertEqual(proc.output.readline(), b"DATA\x00\n")
        self.assertEqual(proc.process.returncode, 0)
        self.assertTrue(proc.input.closed and proc.output.closed)
        proc.close()

    def test_exception_releases_process(self):
        with self.assertRaisesRegex(ValueError, "test failure"):
            with NativeProcess([sys.executable, "-c", "import sys; sys.stdin.read()"]) as proc:
                raise ValueError("test failure")
        self.assertEqual(proc.process.returncode, 0)

    def test_invalid_options(self):
        with self.assertRaises(ValueError):
            NativeProcess([])
        with self.assertRaises(TypeError):
            NativeProcess([sys.executable], shutdown="stop")
