import unittest

from experiments.scaling import hardware_signature, measure, sample_count, summary
from gfxhpc.workers import Timing


def result(ranks=1, mode="strong"):
    ms = 16 / ranks if mode == "strong" else 16
    return {
        "settings": {"mode": mode, "samples": 2, "width": 8, "height": 4, "repeats": 3},
        "ranks": ranks,
        "cluster": {"hosts": ranks},
        "samples_per_pixel": 2 if mode == "strong" else 2 * ranks,
        "sha256_rgb32f": "digest",
        "trials": [
            {"time_ms": t, "collect_ms": 1, "remote_bytes": 0, "imbalance": 0}
            for t in (ms, ms + 1, ms - 1)
        ],
    }


class ScalingTests(unittest.TestCase):
    def test_strong_scaling_sorts_baseline_and_checks_output(self):
        pair = result(2)
        rows = summary([pair, result()])
        self.assertEqual(rows[1]["speedup"], 2)
        self.assertEqual(rows[1]["efficiency"], 1)
        self.assertEqual(rows[1]["mad_ms"], 1)
        pair["sha256_rgb32f"] = "different"
        with self.assertRaisesRegex(ValueError, "image bytes"):
            summary([result(), pair])

    def test_weak_scaling_keeps_primary_samples_per_rank(self):
        pair = result(2, "weak")
        pair["sha256_rgb32f"] = "different"
        rows = summary([result(1, "weak"), pair])
        self.assertIsNone(rows[1]["speedup"])
        self.assertEqual(rows[1]["efficiency"], 1)
        self.assertEqual(rows[1]["primary_samples_s"], rows[0]["primary_samples_s"] * 2)
        with self.assertRaisesRegex(ValueError, "divisible"):
            sample_count("weak", 3, 4, 2)

    def test_incomplete_or_incompatible_runs(self):
        invalid = result(2)
        invalid["trials"].pop()
        for series in (
            [result(2)],
            [result(), result()],
            [result(), invalid],
            [result(), result(2, "weak")],
            [result(), dict(result(2), samples_per_pixel=4)],
        ):
            with self.subTest(series=series), self.assertRaises(ValueError):
                summary(series)

    def test_checks_transfer_and_imbalance(self):
        counts = {"r0/cpu:0": 3, "r1/cpu:0": 2}
        durations = {"r0/cpu:0": 3.0, "r1/cpu:0": 1.0}
        timing = Timing(4.0, durations, {}, 0.1, 192)
        row = measure(timing, 8, counts)
        self.assertEqual(row["imbalance"], 0.5)
        with self.assertRaisesRegex(ValueError, "RGB"):
            measure(timing, 7, counts)

    def test_pci_addresses_can_differ_but_gpu_models_must_match(self):
        system = {"cpu": "test", "machine": "x86_64", "python": "3.13"}
        nodes = [
            {"devices": [key], "source_hash": "src", "system": system}
            for key in ("first", "second")
        ]
        devices = {
            "first": {"description": "GPU A PCI 00:01", "sha256": "binary"},
            "second": {"description": "GPU A PCI 00:03", "sha256": "binary"},
        }
        hardware = hardware_signature({"nodes": nodes}, devices)
        self.assertEqual(hardware["backend_device"], "GPU A")
        devices["second"]["description"] = "GPU B PCI 00:03"
        with self.assertRaisesRegex(ValueError, "identical devices"):
            hardware_signature({"nodes": nodes}, devices)
