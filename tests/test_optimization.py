import math
import unittest

from gfxhpc.optimization import optimize


def score(pair):
    return {"error": pair[0], "throughput": pair[1]}


class OptimizationTests(unittest.TestCase):
    def test_limits_mixed_directions_and_ties(self):
        points = [(2, 4), (1, 2), (1, 1), (2, 4), (3, 10)]
        rows = optimize(
            score,
            points,
            objectives={"error": "min", "throughput": "max"},
            limits={"error": 2},
            repeats=2,
            workers=2,
        )
        self.assertEqual([row.item for row in rows], points)
        self.assertEqual([row.pareto for row in rows], [True, True, False, True, False])
        self.assertFalse(rows[-1].feasible)
        self.assertTrue(all(len(row.trials) == 2 for row in rows))
        self.assertTrue(all(row.metrics["time_ms"] >= 0 for row in rows))

    def test_warmup_and_median(self):
        readings = iter([80, 2, 9, 1])
        rows = optimize(
            lambda _: {"error": next(readings)},
            [0],
            objectives={"time_ms": "min"},
            limits={"error": 1},
            repeats=3,
            warmup=1,
        )
        self.assertEqual(rows[0].metrics["error"], 2)
        self.assertFalse(rows[0].feasible or rows[0].pareto)

    def test_invalid_metrics(self):
        for result in (None, {"time_ms": 1}, {"error": math.nan}, {"error": True}, {}):
            with self.subTest(result=result), self.assertRaises(ValueError):
                optimize(lambda _, value=result: value, [0], objectives={"error": "min"})
        with self.assertRaisesRegex(ValueError, "same metric names"):
            optimize(lambda key: {key: 1}, ["a", "b"], objectives={"time_ms": "min"})

    def test_invalid_settings(self):
        for options in ({"warmup": -1}, {"repeats": 0}, {"limits": {"error": math.inf}}):
            with self.assertRaises(ValueError):
                optimize(score, [(1, 2)], objectives={"error": "min"}, **options)
        with self.assertRaises(ValueError):
            optimize(score, [(1, 2)], objectives={"error": "less"})
        with self.assertRaises(ValueError):
            optimize(score, [], objectives={"error": "min"})
