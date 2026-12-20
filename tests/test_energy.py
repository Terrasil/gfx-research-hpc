"""Sensor contract tests. No driver, elevated permission or physical meter required."""

import ctypes as ct
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gfxhpc import energy


class CounterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{value}\n", encoding="ascii")
        return path

    def package(self, directory="cpu", count=9_500_000):
        self.write(f"{directory}/name", "package-0")
        self.write(f"{directory}/max_energy_range_uj", 10_000_000)
        return "rapl:" + str(self.write(f"{directory}/energy_uj", count))

    def test_empty_configuration_and_invalid_transitions(self):
        meter = energy.create_meter([])
        with self.assertRaises(RuntimeError):
            meter.stop()
        meter.start()
        with self.assertRaises(RuntimeError):
            meter.start()
        self.assertEqual(meter.stop(), {})
        self.assertEqual(meter.describe(), {})

    def test_rapl_wrap_and_hwmon_without_float_cancellation(self):
        cpu = self.package()
        start = 2**60
        gpu = "hwmon:" + str(self.write("gpu/energy2_input", start))
        meter = energy.create_meter([cpu, gpu])
        meter.start()
        self.write("cpu/energy_uj", 750_000)
        self.write("gpu/energy2_input", start + 1)
        self.assertEqual(meter.stop(), {cpu: 1.25, gpu: 1e-6})
        self.assertEqual(meter.describe()[cpu]["wrap_ticks"], 10_000_000)
        json.dumps(meter.describe(), allow_nan=False)

    def test_invalid_source_fails_before_measurement(self):
        for source in ("watts:cpu", "rapl:", "hwmon:power1_input", "nvml:0", "amdsmi:1"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                energy.create_meter([source])
        with self.assertRaises(RuntimeError):
            energy.create_meter([f"wall:{self.root / 'absent'}"])
        with self.assertRaises(ValueError):
            energy.create_meter([1])

    def test_rapl_range_and_package_name(self):
        with self.assertRaises(RuntimeError):
            energy.create_meter([self.package(count=10_000_001)])
        cpu = self.package()
        self.write("cpu/name", "core")
        with self.assertRaises(ValueError):
            energy.create_meter([cpu])
        cpu = self.package()
        self.write("cpu/max_energy_range_uj", 0)
        with self.assertRaises(ValueError):
            energy.create_meter([cpu])

    def test_duplicate_domains_and_wall_plus_components_are_rejected(self):
        cpu = self.package()
        with self.assertRaises(ValueError):
            energy.create_meter([cpu, self.package("alias")])
        with self.assertRaises(ValueError):
            energy.create_meter([cpu, f"wall:{self.root / 'counter'}"])

    def test_wall_accepts_fractional_joules_and_rejects_stale_or_invalid_values(self):
        source = "wall:" + str(self.write("counter", 700.0))
        meter = energy.create_meter([source])
        meter.start()
        self.write("counter", 701.25)
        self.assertEqual(meter.stop(), {source: 1.25})
        for invalid in [701.25, 700.0, -1.0, "inf", "nan", "", "2 W"]:
            self.write("counter", 701.25)
            meter.start()
            self.write("counter", invalid)
            with self.subTest(value=invalid), self.assertRaises((ValueError, RuntimeError)):
                meter.stop()

    def test_unplugged_sensor_does_not_produce_zero_or_partial_result(self):
        path = self.write("energy1_input", 1)
        meter = energy.create_meter([self.package(), f"hwmon:{path}"])
        meter.start()
        path.unlink()
        self.write("cpu/energy_uj", 9_750_000)
        with self.assertRaises(RuntimeError):
            meter.stop()


class FakeNvml:
    uuid = b"GPU-66bf85a3-31cc-4fad-9c3e-80f46725edd8"
    energy_mj = 6000
    status = 0

    def nvmlDeviceGetHandleByPciBusId_v2(self, device, pointer):
        ct.cast(pointer, ct.POINTER(ct.c_void_p))[0] = 123
        return 0

    nvmlDeviceGetHandleByUUID = nvmlDeviceGetHandleByPciBusId_v2

    def nvmlDeviceGetUUID(self, handle, buffer, length):
        buffer.value = self.uuid
        return 0

    def nvmlDeviceGetTotalEnergyConsumption(self, handle, pointer):
        ct.cast(pointer, ct.POINTER(ct.c_ulonglong))[0] = self.energy_mj
        return self.status


class FakeAmdSmi:
    ticks = 1_000_000
    resolution = 2.5
    bdf = None

    def amdsmi_get_processor_handle_from_bdf(self, bdf, pointer):
        self.bdf = bdf.value
        ct.cast(pointer, ct.POINTER(ct.c_void_p))[0] = 123
        return 0

    def amdsmi_get_energy_count(self, handle, count, resolution, timestamp):
        ct.cast(count, ct.POINTER(ct.c_uint64))[0] = self.ticks
        ct.cast(resolution, ct.POINTER(ct.c_float))[0] = self.resolution
        return 0


class DriverTests(unittest.TestCase):
    def test_nvidia_uuid_alias_and_status(self):
        driver = FakeNvml()
        pci = "nvml:0000:01:00.0"
        uuid = "nvml:" + driver.uuid.decode("ascii")
        with patch.object(energy, "_nvml", return_value=driver):
            meter = energy.create_meter([pci])
            meter.start()
            driver.energy_mj += 1250
            self.assertEqual(meter.stop(), {pci: 1.25})
            with self.assertRaises(ValueError):
                energy.create_meter([pci, uuid])
            driver.status = 3
            with self.assertRaisesRegex(RuntimeError, "status 3"):
                energy.create_meter([uuid])

    def test_amd_resolution_and_pci_packing(self):
        driver = FakeAmdSmi()
        source = "amdsmi:0001:03:02.1"
        with patch.object(energy, "_amdsmi", return_value=driver):
            meter = energy.create_meter([source])
            self.assertEqual(driver.bdf, 0x10311)
            meter.start()
            driver.ticks += 500_000
            self.assertAlmostEqual(meter.stop()[source], 1.25)
            driver.resolution = 0
            with self.assertRaises(RuntimeError):
                meter.start()

    def test_discovery_skips_invalid_candidates(self):
        devices = ["nvml:0", "nvml:0000:02:00.0"]
        with (
            patch.object(energy, "_nvml", return_value=FakeNvml()),
            patch.object(energy, "_nvml_candidates", return_value=devices),
            patch.object(energy, "_linux_candidates", return_value=[]),
        ):
            result = energy.discover()
            self.assertEqual(result["sources"], devices[1:])
            self.assertEqual(len(result["warnings"]), 1)


if __name__ == "__main__":
    unittest.main()
