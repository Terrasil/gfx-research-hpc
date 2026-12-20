"""Controls for the sampling, metering and full-frame audit of a delivered image."""

import csv
import hashlib
import io
import json
import math
import struct
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from experiments.payoff import EnergyWindow, main
from experiments.payoff_config import AUDIT_SEEDS, arguments
from experiments.progressive import execute, forecast, merge
from gfxhpc.images import rmse
from gfxhpc.energy import Counter, Meter
from tools.verify_payoff import check_run


def pixel(value):
    return struct.pack("<3f", value, value, value)


class Stream:
    """The i-th ray returns i in all three channels."""

    def __init__(self):
        self.ranges = []

    def __call__(self, offset, count):
        self.ranges.append((offset, count))
        return pixel(offset + (count - 1) / 2)


class PolicyTests(unittest.TestCase):
    def test_equal_predictions_and_prefixes_with_different_charged_work(self):
        reuse = Stream()
        restart = Stream()
        first = execute("reuse", reuse, 4, 32, 0.6)
        second = execute("restart", restart, 4, 32, 0.6)
        self.assertEqual(first.prediction, second.prediction)
        self.assertEqual(first.pilot_error, 1)
        self.assertEqual(first.spp, 16)
        self.assertEqual(first.image, pixel(7.5))
        self.assertEqual(first.image, second.image)
        self.assertEqual(reuse.ranges, [(0, 2), (2, 2), (4, 12)])
        self.assertEqual(restart.ranges, [(0, 2), (2, 2), (0, 16)])

    def test_pilot_can_be_the_entire_output(self):
        stream = Stream()
        result = execute("reuse", stream, 4, 32, 1)
        self.assertEqual(stream.ranges, [(0, 2), (2, 2)])
        self.assertEqual(result.image, pixel(1.5))
        self.assertEqual(result.spp, 4)

    def test_doubling_stops_at_cap_and_reports_predicted_failure(self):
        stream = Stream()
        result = execute("adaptive", stream, 4, 16, 0.1)
        self.assertEqual(stream.ranges, [(0, 2), (2, 2), (4, 4), (8, 8)])
        self.assertEqual(result.image, pixel(7.5))
        self.assertGreater(result.prediction, 0.1)

    def test_noise_and_sizes(self):
        self.assertEqual(forecast(0.0, 4, 16, 0.1), (4, 0))
        self.assertEqual(forecast(0.2, 4, 16, 0.1), (16, 0.1))
        self.assertEqual(forecast(0.4, 4, 16, 0.1), (16, 0.2))
        for bad in (math.inf, math.nan, -1):
            with self.assertRaises(ValueError):
                forecast(bad, 4, 8, 0.1)
        with self.assertRaises(ValueError):
            merge(b"", pixel(1), 2, 2)
        with self.assertRaises(ValueError):
            merge(pixel(0), pixel(1), 0, 1)

    def test_reject_invalid_trials_before_rendering(self):
        for args in (
            ["--limit", "0"], ["--limit", "nan"], ["--repeats", "0"],
            ["--seeds", "7", "7"], ["--seeds", str(AUDIT_SEEDS[1])],
            ["--pilot-spp", "3"], ["--audit-spp", "32"], ["--fixed-spp", "64"],
            ["--algorithm", "ao", "--depth", "2"], ["--views", "open", "open"],
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                arguments(["--out", "never_written", *args])

    def test_meter_readings_and_no_meter_are_distinct(self):
        readings = iter([100, 145])
        meter = Meter({"package": Counter("id", "cpu", lambda: next(readings), 0.5)})
        with patch("experiments.payoff.create_meter", return_value=meter):
            window = EnergyWindow(None, {0: ["package"]})
            window.begin()
            self.assertEqual(window.end(), {"package": 22.5})
        empty = EnergyWindow(None, {0: []})
        empty.begin()
        self.assertEqual(empty.end(), {})


class PayoffIntegrationTests(unittest.TestCase):
    def test_real_worker_independent_audit_and_no_overwrite(self):
        with TemporaryDirectory() as root, redirect_stdout(io.StringIO()):
            target = Path(root) / "measurements"
            args = [
                "--out", str(target), "--views", "cluster", "--seeds", "17", "18",
                "--width", "20", "--height", "12", "--threads", "2", "--repeats", "2",
                "--pilot-spp", "2", "--max-spp", "8", "--fixed-spp", "4", "--audit-spp", "32",
                "--save-linear",
            ]
            self.assertEqual(main(args), 0)
            meta = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["status"], "complete")
            self.assertEqual(meta["methods"], [
                "fixed-2", "fixed-4", "fixed-8", "restart", "reuse", "adaptive"
            ])
            linear = target / "linear" / "cluster"
            a, b = [(linear / f"reference-{s}.rgb32f").read_bytes() for s in AUDIT_SEEDS]
            audit = merge(a, b, 1, 1)
            with (target / "trials.csv").open(encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(len(rows), 24)
            for record in rows:
                name = f"{record['seed']}-{record['method']}.rgb32f"
                image = (linear / name).read_bytes()
                self.assertEqual(hashlib.sha256(image).hexdigest(), record["sha256"])
                self.assertAlmostEqual(rmse(image, audit), float(record["rmse"]))
                self.assertEqual(record["energy_j"], "")
                reference = linear / f"{record['seed']}-fixed-{record['spp']}.rgb32f"
                self.assertLess(rmse(image, reference.read_bytes()), 1e-5)
                count = sum(n for _, n in json.loads(record["segments"]))
                self.assertEqual(count, int(record["computed_spp"]))
            self.assertEqual(check_run(target)["verified_images"], 12)
            corrupt = linear / "17-reuse.rgb32f"
            corrupt.write_bytes(bytes(corrupt.stat().st_size))
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                check_run(target)
            with self.assertRaises(FileExistsError):
                main(args)
            with self.assertRaisesRegex(ValueError, "energy counters"):
                main([*args, "--require-energy"])

    def test_single_host_plan_and_ao(self):
        with TemporaryDirectory() as root, redirect_stdout(io.StringIO()):
            target = Path(root) / "ao"
            config = Path(__file__).resolve().parents[1] / "configs/ao.toml"
            self.assertEqual(main([
                "--out", str(target), "--device-config", str(config), "--plan", "CPU 1T",
                "--algorithm", "ao", "--views", "open", "--seeds", "3", "--repeats", "1",
                "--width", "12", "--height", "9", "--limit", "0.001",
            ]), 0)
            meta = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["threads"], 1)
            self.assertEqual(meta["audit_depth"], 1)
            self.assertEqual(meta["depth"], 1)
