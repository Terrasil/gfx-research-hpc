import tempfile
import unittest
from pathlib import Path

from gfxhpc.build import ROOT
from gfxhpc.config import Cluster, Device, Experiment, load_config, sources_by_rank

LOCAL = (ROOT / "configs/demo.toml").read_text(encoding="utf-8")
MPI = (ROOT / "configs/mpi.toml").read_text(encoding="utf-8")


class ClusterConfigTests(unittest.TestCase):
    def parse(self, content: str) -> Experiment:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.toml"
            path.write_text(content, encoding="utf-8")
            return load_config(path)

    def test_local_defaults_preserve_counter_paths(self):
        config = self.parse(LOCAL.replace("sources = []", 'sources = ["wall:C:/data/joules"]'))
        self.assertEqual(config.cluster, Cluster(1, False))
        self.assertEqual(config.plans[0].devices[0].key, "r0/cpu:0")
        self.assertEqual(sources_by_rank(config), {0: ["wall:C:/data/joules"]})

    def test_device_identity_includes_rank(self):
        self.assertEqual(Device("amd", 3, 64, 1, 7).key, "r7/amd:3")
        config = self.parse(MPI)
        self.assertEqual(sources_by_rank(config), {0: [], 1: []})
        keys = [device.key for device in config.plans[-1].devices]
        self.assertEqual(keys, ["r0/cpu:0", "r1/cpu:0"])

    def test_coordinator_can_be_reserved_for_reference(self):
        text = LOCAL.replace("[workload]", "[cluster]\nsize = 2\n[workload]")
        config = self.parse(text.replace('backend = "cpu"', 'rank = 1, backend = "cpu"'))
        self.assertEqual(config.cluster, Cluster(2, False))
        self.assertEqual({d.rank for plan in config.plans for d in plan.devices}, {1})

    def test_invalid_cluster_settings(self):
        for before, after in (
            ("size = 2", "size = true"),
            ("size = 2", "size = 0"),
            ("size = 2", "size = 3"),
            ("size = 2", ""),
            ("distinct_hosts = false", "distinct_hosts = 0"),
            ("distinct_hosts = false", "distinct_nodes = false"),
            ("rank = 1", "rank = true"),
            ("rank = 1", "rank = -1"),
            ("rank = 1", "rank = 2"),
        ):
            with self.subTest(after=after), self.assertRaises(ValueError):
                self.parse(MPI.replace(before, after))

    def test_duplicate_device_is_invalid_even_with_different_tuning(self):
        text = MPI.replace(
            'rank = 1, backend = "cpu", threads = 2, weight = 2',
            'rank = 0, backend = "cpu", threads = 1, weight = 2',
        )
        with self.assertRaisesRegex(ValueError, "once per plan"):
            self.parse(text)

    def test_energy_labels_strip_only_the_rank(self):
        sources = (
            '["r0/rapl:/sys/cpu/energy_uj", "r1/wall:D:/data/joules", "r0/amdsmi:0000:03:00.0"]'
        )
        config = self.parse(MPI.replace("sources = []", f"sources = {sources}"))
        self.assertEqual(
            sources_by_rank(config),
            {
                0: ["rapl:/sys/cpu/energy_uj", "amdsmi:0000:03:00.0"],
                1: ["wall:D:/data/joules"],
            },
        )

    def test_same_counter_path_on_separate_hosts_is_valid(self):
        config = self.parse(MPI.replace("sources = []", 'sources = ["r0/wall:/j", "r1/wall:/j"]'))
        self.assertEqual(sources_by_rank(config), {0: ["wall:/j"], 1: ["wall:/j"]})

    def test_energy_coverage_and_syntax(self):
        for values in (
            '["r0/wall:/j"]',
            '["wall:/j", "r1/wall:/j"]',
            '["r00/wall:/j", "r1/wall:/j"]',
            '["r0/wall:/j", "r2/wall:/j"]',
            '["r0/wall:/j", "r1/wall:"]',
            '["r0/wall:/j", "r1/fake:/j"]',
            '["r0/wall:/j", "r1/wall:/j", "r1/rapl:/sys/energy_uj"]',
            '["r0/wall:/j", "r1/wall:/j", "r0/wall:/another"]',
            '["r0/wall:/j", "r1/wall:/j", "r0/wall:/j"]',
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.parse(MPI.replace("sources = []", f"sources = {values}"))

    def test_both_vendor_templates(self):
        mixed = load_config(ROOT / "configs/mpi_mixed.toml")
        self.assertEqual(mixed.cluster, Cluster(2, True))
        self.assertEqual(
            [device.key for device in mixed.plans[-1].devices],
            ["r0/cpu:0", "r0/amd:0", "r1/cpu:0", "r1/cuda:0"],
        )
        cpu = load_config(ROOT / "configs/mpi3.toml")
        self.assertEqual(cpu.cluster, Cluster(3, False))
        self.assertEqual({device.rank for device in cpu.plans[1].devices}, {1, 2})


if __name__ == "__main__":
    unittest.main()
