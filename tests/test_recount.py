"""Recompute a synthetic HPC-01 archive, then catch independent corruptions."""

import csv
import io
import itertools
import json
import random
import unittest
import zipfile

from experiments import recount


def encode(rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


class RecountTests(unittest.TestCase):
    def setUp(self):
        self.meta = dict(
            pilot_id="HPC-01-CPU", status="complete", repeats=3,
            views={name: {"reference_noise": 0.01} for name in recount.HISTORY},
            methods=recount.METHODS, seeds=recount.SEEDS, limit=0.14, gate_factor=0.7,
            energy_sources=[], refs=[9901201, 9913457], warm=753019, order_seed=926457,
        )
        self.raw, self.paired, self.summary = [], [], []
        for view, seed in itertools.product(recount.HISTORY, recount.SEEDS):
            for i, dt in enumerate((0.2, -0.5, 0), 1):
                order = self.meta["methods"].copy()
                random.Random(f"926457/{view}/{seed}/{i}").shuffle(order)
                for pos, method in enumerate(order, 1):
                    fixed = method.startswith("fixed-")
                    spp = int(method[6:]) if fixed else 4
                    row = dict(
                        view=view, seed=seed, method=method, spp=spp, ms=spp, energy_j="",
                        pilot_error="" if fixed else 0.05, prediction="" if fixed else
                        (0.06 if method == "reuse20" else 0.05),
                        rmse=0.1, passed=True, reference_noise=0.01, sha256="a" * 64,
                    )
                    self.raw.append(dict(row, repeat=i, position=pos, ms=spp + dt))
                    if i == 1:
                        self.paired.append(row)
        for group in [*recount.HISTORY, "all", "moved"]:
            count = {"all": 12, "moved": 8}.get(group, 4)
            for method in recount.METHODS:
                fixed = method.startswith("fixed-")
                spp = int(method[6:]) if fixed else 4
                self.summary.append(dict(
                    view=group, method=method, cases=count, passed=count, lost_vs_16=0,
                    gained_vs_16=0, false_accepts="" if fixed else 0, mean_spp=spp,
                    mean_ms=spp, mean_rmse=0.1, max_rmse=0.1,
                    saved_vs_16_pct=100 * (1 - spp / 16), mean_j="",
                ))

    def archive(self, extra=False):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            z.writestr("manifest.json", json.dumps(self.meta))
            z.writestr("PODSUMOWANIE.txt", "Human-readable summary")
            for name in ("raw", "paired", "summary"):
                z.writestr(name + ".csv", encode(getattr(self, name)))
            if extra:
                z.writestr("../unexpected", "reject")
        data.seek(0)
        return data

    def test_in_memory_archive_and_replay(self):
        report = recount.recount(self.archive())
        self.assertIn("432 timings | 144 medians | 60 summaries", report)
        self.assertIn("Gate stopped at 4 spp in 12/12 cases", report)
        self.assertIn("11.33", report)
        self.assertIn("29.17", report)
        self.assertIn("Additional seeds", report)

    def test_unknown_entries_and_incomplete_run(self):
        with self.assertRaisesRegex(ValueError, "ZIP"):
            recount.recount(self.archive(extra=True))
        self.meta["status"] = "incomplete"
        with self.assertRaisesRegex(ValueError, "complete"):
            recount.recount(self.archive())

    def test_invalid_median_and_wrong_summary(self):
        self.paired[0]["ms"] += 1
        with self.assertRaisesRegex(ValueError, "median"):
            recount.recount(self.archive())
        self.paired[0]["ms"] -= 1
        self.summary[0]["saved_vs_16_pct"] = 17
        with self.assertRaisesRegex(ValueError, "saved_vs_16_pct"):
            recount.recount(self.archive())

    def test_missing_trial_and_invalid_rmse(self):
        self.raw[0]["rmse"] = float("nan")
        with self.assertRaisesRegex(ValueError, "RMSE"):
            recount.recount(self.archive())
        self.raw.pop(0)
        with self.assertRaisesRegex(ValueError, "Missing raw trials"):
            recount.recount(self.archive())
