import unittest

from gfxhpc.planning import Device, partition, weights


class ResourceTests(unittest.TestCase):
    def test_partition_covers_work_once(self):
        plan = (Device("cpu", 0, 4, 1), Device("amd", 0, 128, 3))
        groups = partition(24, plan)
        self.assertEqual(list(map(len, groups)), [6, 18])
        self.assertEqual(sorted(groups[0] + groups[1]), list(range(24)))

    def test_invalid_assignments(self):
        with self.assertRaises(ValueError):
            partition(20, (Device("cpu", 0, 1, 0),))
        with self.assertRaises(ValueError):
            weights({"a": 1, "b": 2}, 1)
        with self.assertRaises(ValueError):
            weights({"a": float("nan")}, 2)

    def test_capacity_is_proportional_to_rate(self):
        self.assertEqual(weights({"slow": 8, "fast": 2}, 10), {"slow": 2, "fast": 8})
