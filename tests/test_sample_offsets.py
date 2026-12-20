"""Protect progressive rendering against repeated or out-of-range sample indices."""

import math
import subprocess
import unittest
from dataclasses import replace

from gfxhpc.build import binary
from gfxhpc.config import Candidate, Frame
from gfxhpc.images import select_rows
from gfxhpc.rendering import uniform_plan
from gfxhpc.workers import Pool


class SampleOffsetTests(unittest.TestCase):
    def setUp(self):
        self.plan = uniform_plan(1, threads=2)
        self.job = Candidate("full", 8, 3, self.plan)

    def test_candidate_range(self):
        self.assertEqual(self.job.sample_offset, 0)
        replace(self.job, sample_offset=1048576 - self.job.samples)
        for offset in (-1, 1048576 - self.job.samples + 1, 1.5, True):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                replace(self.job, sample_offset=offset)
        for samples in (0, -1, 1048577, 1.5, True):
            with self.subTest(samples=samples), self.assertRaises(ValueError):
                replace(self.job, samples=samples)

    def test_native_worker_rejects_malformed_ranges(self):
        for offset in ("-1", "1048575", "2147483648", "missing"):
            with self.subTest(offset=offset):
                command = f"prepare_range {offset} 1 1 2 1 0 0 514 1 1 0\n"
                worker = subprocess.run(
                    [str(binary("cpu")), "0"],
                    input=command,
                    text=True,
                    capture_output=True,
                    timeout=10,
                )
                self.assertNotEqual(worker.returncode, 0)
                self.assertNotIn("OK", worker.stdout)
                self.assertIn("Worker error", worker.stderr)

    def test_split_stream_matches_prefix_and_resets_offset(self):
        with Pool() as pool:
            pool.open((self.plan,))
            for algorithm, depth in (("path", 3), ("ao", 1)):
                with self.subTest(algorithm=algorithm):
                    frame = Frame(algorithm, "cluster", 21, 12)
                    job = replace(self.job, depth=depth)
                    self.check_stream(pool, frame, job)

    def check_stream(self, pool, frame, job):
        def draw(candidate, rows):
            pool.prepare(frame, candidate, rows, 514)
            pool.render(1)
            return bytes(pool.image())

        all_rows = list(range(frame.height))
        selected = [1, 3, 5, 6, 10]
        full = draw(job, all_rows)
        initial = draw(replace(job, samples=3), all_rows)
        tail_job = replace(job, samples=5, sample_offset=3)
        tail = draw(tail_job, all_rows)
        self.assertEqual(draw(tail_job, selected), select_rows(tail, frame.width, selected))
        self.assertNotEqual(tail, draw(replace(job, samples=5), all_rows))
        self.assertEqual(draw(job, all_rows), full)

        channels = (memoryview(image).cast("f") for image in (initial, tail, full))
        for first, last, expected in zip(*channels, strict=True):
            actual = (3 * first + 5 * last) / 8
            # Grouping sums differently can change the last bits of RGB32F.
            self.assertTrue(math.isclose(actual, expected, rel_tol=2e-6, abs_tol=1e-7))
