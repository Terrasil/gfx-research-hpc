import unittest
from array import array

from experiments.stop_probe import METHODS, aggregate, decide, summarize
from gfxhpc.images import rmse


def pixel(x):
    return array("f", [x] * 3).tobytes()


class StopProbeTests(unittest.TestCase):
    def simulate(self, method, delta):
        segments = []

        def draw(offset, count):
            segments.append((offset, count))
            return pixel(delta if offset == 2 else 0)

        result = decide(method, draw)
        self.assertEqual([x for k, n in segments for x in range(k, k+n)], list(range(result.spp)))
        return result

    def test_intermediate_counts(self):
        for n in (4,8,10,12,16):
            self.assertEqual(self.simulate(f"fixed-{n}",0).spp, n)

    def test_gate_stops_or_keeps_all_pilot_samples(self):
        self.assertEqual(self.simulate("gate",0.125).spp, 4)
        result = self.simulate("gate",0.25)
        self.assertEqual(result.spp,16)
        self.assertAlmostEqual(rmse(result.image,pixel(0.25*2/16)),0)

    def test_margin_and_cap(self):
        self.assertEqual(self.simulate("reuse",0.25).spp,4)
        self.assertEqual(self.simulate("reuse20",0.25).spp,8)
        self.assertEqual(self.simulate("reuse20",5).spp,32)
        with self.assertRaises(ValueError):
            self.simulate("invalid",0)

    def test_paired_aggregation(self):
        rows = [dict(view="platform-moved", seed=1, method=m, repeat=i, sha256=m,
                     ms=(1.0,2.0,90.0)[i-1], spp=16, energy_j=None, prediction=0.1,
                     passed=m!="reuse", rmse=0.2 if m=="reuse" else 0.1)
                for i in [1,2,3] for m in METHODS]
        summary = summarize(aggregate(rows,3))
        reuse = next(row for row in summary if row["view"]=="moved" and row["method"]=="reuse")
        self.assertEqual((reuse["cases"],reuse["mean_ms"],reuse["lost_vs_16"],reuse["false_accepts"]),
                         (1,2.0,1,1))
        with self.assertRaises(ValueError):
            aggregate(rows[:-1],3)
        rows[0]["sha256"]="different"
        with self.assertRaises(ValueError):
            aggregate(rows,3)
