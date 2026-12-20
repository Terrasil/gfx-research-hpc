import tempfile
import unittest
from pathlib import Path

from experiments.payoff_report import write_report


def fixture(metered=False):
    manifest = {
        "backend": "cpu",
        "threads": 4,
        "ranks": 1,
        "hosts": 1,
        "algorithm": "path",
        "width": 48,
        "height": 27,
        "depth": 3,
        "audit_depth": 6,
        "audit_spp": 64,
        "seeds": [514, 515],
        "repeats": 3,
        "limit": 0.1,
        "views": ["cluster"],
        "baseline": "fixed-8",
        "pilot_spp": 2,
        "max_spp": 32,
    }
    summary = []
    for method, time_ms in [
        ("fixed-8", 8.0),
        ("reuse", 10.0),
        ("restart", 12.5),
        ("adaptive", 11.0),
    ]:
        summary.append({
            "method": method,
            "cases": 2,
            "passed": 2 if method == "fixed-8" else 1,
            "mean_ms": time_ms,
            "mean_j": time_ms / 10 if metered else None,
            "mean_spp": 8,
            "mean_rmse": 0.09,
            "max_rmse": 0.09 if method == "fixed-8" else 0.11,
            "false_accepts": None if method == "fixed-8" else 1,
        })
    views = [dict(row, view="cluster", reference_noise=0.05) for row in summary]
    return manifest, summary, views


class PayoffReportTests(unittest.TestCase):
    def generate(self, manifest, summary, views):
        with tempfile.TemporaryDirectory() as folder:
            write_report(Path(folder), manifest, summary, views)
            return (Path(folder) / "report.html").read_text(encoding="utf-8")

    def test_comparisons_retain_failures_and_hide_unknown_energy(self):
        html = self.generate(*fixture())
        self.assertIn("20,0% krócej", html)
        self.assertIn("25,0% dłużej", html)
        self.assertIn("1/2", html)
        self.assertIn("2/2", html)
        self.assertNotIn("Energia [J]", html)
        self.assertIn("nie mierzono energii", html)
        self.assertNotIn("previews/", html)
        for link in ("paired.csv", "views.csv", "summary.csv", "manifest.json", "trials.csv"):
            self.assertIn(f'href="{link}"', html)

    def test_metered_with_noisy_reference_and_escaped_view(self):
        manifest, summary, views = fixture(metered=True)
        manifest["views"] = ["<script>"]
        for row in views:
            row.update(view="<script>", reference_noise=0.11)
        html = self.generate(manifest, summary, views)
        self.assertIn("Energia [J]", html)
        self.assertIn('<td class="warn">0,1100</td>', html)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
