import unittest
from dataclasses import replace
from unittest.mock import patch

from gfxhpc.build import ROOT
from gfxhpc.cluster import MpiSession, qualified
from gfxhpc.config import Device, load_config
from gfxhpc.execution import check_launch, prevent_parallel_writers
from gfxhpc.layout import Layout


class LayoutTests(unittest.TestCase):
    def test_interleaved_devices_with_idle_coordinator(self):
        devices = (
            Device("cpu", 0, 3, 5, 2),
            Device("cuda", 0, 64, 3, 1),
            Device("amd", 1, 128, 7, 2),
        )
        layout = Layout.make(3, 4, 79, devices)
        self.assertEqual(layout.counts[0], 0)
        self.assertEqual(sum(layout.counts), 4 * 79 * 12)
        self.assertEqual(len(layout.shards[2]), 2)
        pixels = [bytes([index]) * layout.stride for index in range(79)]
        packed = bytearray(b"".join(pixels[i] for group in layout.positions for i in group))
        result = bytearray(len(packed))
        layout.restore(packed, result)
        self.assertEqual(result, b"".join(pixels))
        for rank, shards in enumerate(layout.shards):
            for device, indices in shards:
                self.assertEqual(device.rank, rank)
                global_rows = [layout.positions[rank][i] for i in indices]
                self.assertEqual(sorted(global_rows), global_rows)

    def test_reject_short_transfers_and_unknown_rank(self):
        a = Device("cpu", 0, 2, 1, 1)
        with self.assertRaises(ValueError):
            Layout.make(1, 4, 5, (a,))
        layout = Layout.make(2, 4, 5, (a,))
        with self.assertRaises(ValueError):
            layout.restore(bytearray(239), bytearray(240))

    def test_ranked_counter_keys(self):
        rows = [{"v": {"package": 20}}, {"v": {"package": 30}}]
        self.assertEqual(qualified(rows, "v"), {"r0/package": 20, "r1/package": 30})
        self.assertEqual(qualified(rows[:1], "v"), {"package": 20})

    def test_reject_mpi_profile_in_local_mode(self):
        config = load_config(ROOT / "configs/mpi.toml")
        with self.assertRaisesRegex(ValueError, "Expected 2 MPI ranks"):
            check_launch(config, None)

    def test_same_host_guard(self):
        config = load_config(ROOT / "configs/mpi_hosts.toml")
        session = object.__new__(MpiSession)
        session.size = 2
        session.hosts = ["host1", "host1"]
        with self.assertRaises(ValueError):
            session.check_hosts(config, False)
        flexible = replace(config, cluster=replace(config.cluster, distinct_hosts=False))
        with self.assertRaises(ValueError):
            session.check_hosts(flexible, True)
        session.check_hosts(flexible, False)
        session.hosts = ["host1", "host2"]
        session.check_hosts(config, True)

    def test_guard_against_multiple_writers(self):
        with patch.dict("os.environ", {"OMPI_COMM_WORLD_SIZE": "2"}):
            with self.assertRaisesRegex(RuntimeError, "gfxhpc.mpi"):
                prevent_parallel_writers()
