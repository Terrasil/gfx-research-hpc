import unittest

from experiments.payoff_stats import summarize


def trials(view="open", seed=2, success=True, factor=1.0, metered=False):
    data = []
    for method, spp, ms in (
        ("fixed-16", 16, 10),
        ("fixed-4", 4, 6),
        ("reuse", 4, 18),
        ("restart", 4, 21),
        ("adaptive", 16, 14),
    ):
        for repeat, duration in enumerate((ms + 100, ms - 1, ms), 1):
            data.append({
                "view": view,
                "seed": seed,
                "repeat": repeat,
                "method": method,
                "spp": spp,
                "passed": success,
                "predicted_pass": None if method.startswith("fixed-") else method != "adaptive",
                "time_ms": duration * factor,
                "energy_j": duration * factor / 2 if metered else None,
                "rmse": 0.125 if success else 0.5,
                "reference_noise": 0.01,
                "sha256": f"digest-{seed}-{view}-{spp}",
            })
    return data


class PayoffStatsTests(unittest.TestCase):
    def test_equal_block_weights_and_all_costs_including_failures(self):
        rows = trials(metered=True) + trials(seed=3, success=False, factor=3, metered=True)
        summary, views, paired = summarize(rows[::-1], "fixed-16")
        order = ["fixed-4", "fixed-16", "restart", "reuse", "adaptive"]
        self.assertEqual([r["method"] for r in summary], order)
        self.assertEqual(len(views), 5)
        self.assertEqual(len(paired), 2)
        reuse = summary[3]
        self.assertEqual(reuse["cases"], 2)
        self.assertEqual(reuse["passed"], 1)
        self.assertEqual(reuse["mean_ms"], 36)
        self.assertEqual(reuse["mean_j"], 18)
        self.assertEqual(reuse["ms_per_success"], 72)
        self.assertEqual(reuse["j_per_success"], 36)
        self.assertEqual(reuse["vs_baseline_pct"], -80)
        self.assertEqual(reuse["false_accepts"], 1)
        self.assertEqual(reuse["mean_rmse"], 0.3125)
        self.assertEqual(reuse["max_rmse"], 0.5)
        self.assertIsNone(summary[0]["false_accepts"])
        self.assertEqual(summary[4]["false_accepts"], 0)

    def test_pairing_and_projections_keep_audit_failures_visible(self):
        rows = trials() + trials(view="cluster", success=False)
        _, views, pairs = summarize(rows, "fixed-16")
        self.assertEqual(len(views), 10)
        failed, ok = pairs
        self.assertEqual(failed["view"], "cluster")
        self.assertIsNone(failed["break_even_frames"])
        self.assertIsNone(failed["projected_reuse_10_ms"])
        self.assertIsNone(failed["oracle_fixed_ms"])
        self.assertEqual(ok["oracle_fixed_spp"], 4)
        self.assertEqual(ok["oracle_fixed_ms"], 6)
        self.assertEqual(ok["saved_vs_restart_ms"], 3)
        self.assertEqual(ok["saved_vs_adaptive_ms"], -4)
        self.assertEqual(ok["saved_vs_baseline_ms"], -8)
        self.assertEqual(ok["break_even_frames"], 3)  # 18 + 2 * 6 = 3 * 10
        self.assertEqual(ok["projected_reuse_10_ms"], 72)
        self.assertEqual(ok["projected_baseline_10_ms"], 100)

    def test_no_success_no_energy_and_no_crossover(self):
        summary, _, _ = summarize(trials(success=False), "fixed-4")
        for row in summary:
            for field in ("ms_per_success", "j_per_success", "mean_j"):
                self.assertIsNone(row[field])
        _, _, pairs = summarize(trials(), "fixed-4")
        self.assertIsNone(pairs[0]["break_even_frames"])
        self.assertEqual(pairs[0]["projected_baseline_10_ms"], 60)

    def test_incomplete_or_unstable_cases(self):
        valid = trials()
        broken = [
            [],
            valid[:-1],
            valid + valid[:1],
            valid[:-3],
            valid + trials(seed=9)[3:],
            valid + trials(seed=9, metered=True),
        ]
        for change in (
            {"spp": 8}, {"time_ms": 0}, {"rmse": float("nan")}, {"passed": False},
            {"reference_noise": -0.5}, {"sha256": "changed"}, {"repeat": 0},
        ):
            broken.append([dict(valid[0], **change), *valid[1:]])
        for i, rows in enumerate(broken):
            with self.subTest(case=i), self.assertRaises(ValueError):
                summarize(rows, "fixed-16")
        for row in valid:
            if row["method"] == "restart":
                row["spp"] = 16
        with self.assertRaisesRegex(ValueError, "Sample counts"):
            summarize(valid, "fixed-16")
