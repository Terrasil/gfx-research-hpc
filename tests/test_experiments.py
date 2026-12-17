"""Small deterministic experiments without a renderer, assets or energy counters."""

import hashlib
import json
import math
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from experiments import catalog
from experiments.live import run_window, totals
from experiments.measure import seed_blocks, summarize
from experiments.policies import Ledger, Limit, Observations, decisions, fronts
from experiments.replay import read_block, score


def sample(key, ms, joules, error=0.1):
    return {
        "id": key,
        "plan": key,
        "samples": 4,
        "depth": 2,
        "rmse": error,
        **summarize([{"batch_ms": ms, "batch_j": joules, "batch": 1}]),
    }


def observations():
    full = [sample(key, 10 * i, i) for i, key in enumerate("ABCD", start=1)]
    pilot = [sample(key, i, 0.1 * i) for i, key in enumerate("ABCD", start=1)]
    full_ref = summarize([{"batch_ms": 25, "batch_j": 2, "batch": 1}])
    pilot_ref = summarize([{"batch_ms": 5, "batch_j": 1, "batch": 1}])
    return Observations(full, pilot, full_ref, pilot_ref)


class DesignTests(unittest.TestCase):
    def test_six_views_with_four_public_and_two_correlated_pairs(self):
        names = catalog.NAMES
        self.assertEqual(len(names), 6)
        self.assertEqual(len(catalog.PUBLIC), 4)
        self.assertEqual(len({view.family for view in catalog.VIEWS}), 4)
        self.assertEqual(set(names) - set(catalog.PUBLIC), {"subway-platform", "subway-train"})
        self.assertEqual(catalog.BY_NAME["subway-platform"].mesh, "subway")
        self.assertEqual(catalog.BY_NAME["subway-train"].mesh, "subway")
        within = set(catalog.transfer_pairs(names, within=True))
        across = set(catalog.transfer_pairs(names, within=False))
        self.assertEqual(len(within), 4)
        self.assertEqual(len(across), 26)
        self.assertIn(("bistro-interior", "bistro-exterior"), within)
        self.assertIn(("subway-train", "subway-platform"), within)
        self.assertEqual(within | across, {(a, b) for a in names for b in names if a != b})

    def test_missing_subway_never_falls_back_to_another_model(self):
        with TemporaryDirectory() as root, patch.object(catalog, "ASSETS", Path(root)):
            with self.assertRaisesRegex(ValueError, "Missing Subway"):
                catalog.load_view("subway-train")
        with self.assertRaisesRegex(ValueError, "duplicates"):
            catalog.select(["subway-platform", "subway-platform"])
        with self.assertRaisesRegex(ValueError, "Unknown"):
            catalog.load_view("platform")

    def test_training_references_and_audits_use_disjoint_random_streams(self):
        blocks = seed_blocks([11, 22, 33], 9086)
        self.assertEqual(blocks, seed_blocks([11, 22, 33], 9086))
        self.assertEqual([b["train"] for b in blocks], [11, 22, 33])
        self.assertEqual(set(blocks[0]), {"train", "reference", "audit_a", "audit_b", "test"})
        self.assertEqual(len({value for block in blocks for value in block.values()}), 15)
        for seeds in ([11, 11], [11, blocks[0]["test"]], [9086], [-1], [2**32]):
            with self.subTest(seeds=seeds), self.assertRaises(ValueError):
                seed_blocks(seeds, 9086)


class MeasurementTests(unittest.TestCase):
    def test_batch_cost_is_distinct_from_per_image_median_and_median_power(self):
        rows = [
            {"batch_ms": 10, "batch_j": 3, "batch": 2},
            {"batch_ms": 20, "batch_j": 2, "batch": 2},
            {"batch_ms": 80, "batch_j": 4, "batch": 2},
        ]
        self.assertEqual(
            summarize(rows),
            dict(time_ms=10, mad_ms=5, energy_j=1.5, power_w_approx=100, cost_ms=110, cost_j=9),
        )
        for energy in (None, 0, -1):
            with self.subTest(energy=energy), self.assertRaises(ValueError):
                summarize([rows[0], dict(rows[1], batch_j=energy)])

    def test_whole_window_sums_node_energy_and_per_node_mean_power(self):
        first = {"seconds": 2, "domains_j": {"cpu": 4, "gpu": 6}}
        second = {"seconds": 3, "domains_j": {"wall": 9}}
        self.assertEqual(totals([first, second]), dict(energy_j=19, sum_mean_power_w=8))
        missing = {"seconds": 2, "domains_j": {}}
        self.assertEqual(totals([missing]), dict(energy_j=None, sum_mean_power_w=None))
        for invalid in ({}, {"cpu": 0}, {"cpu": math.inf}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                totals([first, dict(second, domains_j=invalid)])

    def test_energy_objective_requires_measured_energy_before_rendering(self):
        config = SimpleNamespace(measurement=SimpleNamespace(sources=()))
        for required, objective in [(True, "time_ms"), (False, "energy_j")]:
            args = SimpleNamespace(require_energy=required, objective=objective)
            with (
                patch("experiments.live.check_launch"),
                self.assertRaisesRegex(ValueError, "sources"),
            ):
                run_window(config, args, None)

    def test_power_energy_and_error_produce_different_fronts(self):
        rows = [
            sample("A", 10, 4, 0.2),
            sample("B", 20, 3, 0.2),
            sample("C", 30, 3.5, 0.1),
            sample("D", 50, 5, 0.2),
            sample("U", 60, 1, 0.5),
        ]
        result = fronts(rows, threshold=0.2)
        self.assertEqual(result["feasible"], list("ABCD"))
        self.assertEqual(result["time_power_approx"], list("ABCD"))
        self.assertEqual(result["time_energy"], list("AB"))
        self.assertEqual(result["time_error"], list("AC"))
        self.assertEqual(result["time_energy_error"], list("ABCU"))


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.data = observations()
        self.limit = Limit(0.2, "time_ms", "cost_ms", 1000)

    def test_invalid_budget_threshold_objective_or_fixed_plan(self):
        for invalid in (
            dict(rmse=math.nan),
            dict(rmse=-1),
            dict(budget=math.inf),
            dict(budget=0),
            dict(budget_key="time_ms"),
            dict(objective="rmse"),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                replace(self.limit, **invalid)
        with self.assertRaisesRegex(ValueError, "fixed"):
            decisions(self.data, self.limit, "unknown", 1)

    def test_no_counter_does_not_create_zero_energy(self):
        rows = [sample("A", 10, None)]
        data = Observations(
            rows, rows, {"cost_ms": 2, "cost_j": None}, {"cost_ms": 1, "cost_j": None}
        )
        self.assertIsNone(data.grid_cost("cost_j"))
        self.assertIsNone(fronts(rows, 1)["time_energy"])
        for decision in decisions(data, self.limit, "A", 1):
            self.assertIsNone(decision["cost_j"])
        for limit in (
            replace(self.limit, objective="energy_j"),
            replace(self.limit, budget_key="cost_j"),
        ):
            with self.assertRaisesRegex(ValueError, "Energy"):
                decisions(data, limit, "A", 1)

    def test_ledger_charges_exact_budget_then_hides_timed_out_trial(self):
        limit = replace(self.limit, budget_key="cost_j", budget=3)
        ledger = Ledger(limit, metered=True)
        self.assertTrue(ledger.observe(self.data.full_ref))
        self.assertTrue(ledger.observe(self.data.full[0]))
        self.assertEqual(ledger.report("test", "A")["cost_ms"], 35)
        self.assertFalse(ledger.observe(self.data.full[1]))
        self.assertEqual(ledger.seen, [self.data.full[0]])
        report = ledger.report("test", "A")
        self.assertTrue(report["censored"])
        self.assertIsNone(report["cost_ms"])
        self.assertEqual(report["cost_j"], 3)
        with self.assertRaises(RuntimeError):
            ledger.observe(self.data.full[2])

    def test_censoring_before_reference_blocks_selection_and_costs_full_budget(self):
        limit = replace(self.limit, budget=4)
        fixed, full, pilot = decisions(self.data, limit, "D", 17)
        self.assertEqual((fixed["selected"], fixed["cost_ms"]), ("D", 0))
        for outcome in (full, pilot):
            self.assertTrue(outcome["censored"])
            self.assertIsNone(outcome["selected"])
            self.assertIsNone(outcome["cost_j"])
            self.assertEqual(outcome["cost_ms"], 4)
            self.assertEqual(outcome["observations"], 0)

    def test_checked_transfer_accepts_only_after_three_probes(self):
        source = observations()
        raw, checked = decisions(self.data, self.limit, "D", 42, source)
        self.assertEqual((raw["selected"], raw["cost_ms"]), ("A", 0))
        self.assertTrue(checked["accepted_transfer"])
        self.assertEqual((checked["selected"], checked["observations"]), ("A", 3))
        self.assertEqual(source.grid_cost("cost_ms"), 125)
        self.assertEqual(source.grid_cost("cost_j"), 12)
        _, partial = decisions(self.data, replace(self.limit, budget=6), "D", 42, source)
        self.assertTrue(partial["censored"])
        self.assertFalse(partial["accepted_transfer"])
        self.assertEqual(partial["observations"], 1)

    def test_failed_or_missing_prior_falls_back_to_pilot(self):
        self.data.pilot[0]["rmse"] = 0.21
        for source_feasible in [True, False]:
            source = observations()
            if not source_feasible:
                for row in source.full:
                    row["rmse"] = 0.9
            raw, checked = decisions(self.data, self.limit, "D", 42, source)
            self.assertEqual(raw["selected"], "A" if source_feasible else None)
            self.assertFalse(checked["accepted_transfer"])
            self.assertEqual((checked["selected"], checked["observations"]), ("B", 4))
            self.assertEqual(checked["cost_ms"], 15)

    def test_holdout_rejects_winner_and_keeps_failures_unscored(self):
        _, grid, _ = decisions(self.data, self.limit, "D", 42)
        self.assertEqual(grid["selected"], "A")
        test = observations().full
        test[0]["rmse"] = 0.3
        failed = score(grid, test, self.limit, "D")
        self.assertEqual(failed["status"], "quality_failure")
        self.assertEqual(failed["test_best"], "B")
        self.assertIsNone(failed["relative_regret"])
        self.assertIsNone(failed["break_even_time_ms"])
        absent = score(dict(grid, selected=None), test, self.limit, "D")
        self.assertEqual(absent["status"], "no_selection")
        self.assertIsNone(absent["test_rmse"])

    def test_break_even_requires_strict_savings_in_each_unit(self):
        decision = dict(selected="B", cost_ms=40, cost_j=2)
        result = score(decision, self.data.full, self.limit, "D")
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["relative_regret"], 1)
        self.assertEqual(result["break_even_time_ms"], 3)
        self.assertEqual(result["break_even_energy_j"], 2)

    def test_replay_checks_digests_and_keeps_test_images_out_of_policy_data(self):
        streams = seed_blocks([11], 9086)[0]
        with TemporaryDirectory() as temp:
            path = Path(temp)
            rows = path / "measurements.json"
            record = {
                "references": dict(full_ref=self.data.full_ref, pilot_ref=self.data.pilot_ref),
                "full": self.data.full,
                "pilot": self.data.pilot,
                "test": [dict(row, rmse=0.7) for row in self.data.full],
            }
            rows.write_text(json.dumps(record))
            ancillary = (
                "trials.csv",
                "audit.json",
                "audit_a.rgb32f",
                "audit_b.rgb32f",
                "full_ref.rgb32f",
            )
            for name in ancillary:
                (path / name).write_bytes(name.encode())
            meta = {
                "status": "complete",
                "view": "sponza-intel",
                "seeds": streams,
                "settings": {
                    "workload": {"algorithm": "path"},
                    "measurement": {"sources": ["wall"]},
                },
                "files": {
                    file.name: hashlib.sha256(file.read_bytes()).hexdigest()
                    for file in path.iterdir()
                },
            }
            args = (path, "sponza-intel", "path")
            settings = path / "settings.json"
            settings.write_text(json.dumps(dict(meta, files={})))
            with self.assertRaisesRegex(ValueError, "checksums"):
                read_block(*args, streams)
            settings.write_text(json.dumps(meta))
            _, train, test = read_block(*args, streams)
            self.assertEqual(train, self.data)
            self.assertIsNone(self.limit.best(test))
            with self.assertRaisesRegex(ValueError, "foreign"):
                read_block(*args, dict(streams, test=11))
            rows.write_text("{}")
            with self.assertRaisesRegex(ValueError, "Changed data"):
                read_block(*args, streams)
