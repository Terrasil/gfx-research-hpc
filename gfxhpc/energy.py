"""Read-only, cumulative energy counters. All reported deltas are in joules."""

from __future__ import annotations

import atexit
import ctypes as ct
import math
import os
import re
import sys
from collections.abc import Callable, Iterator
from ctypes.util import find_library
from dataclasses import dataclass
from functools import cache
from pathlib import Path


@dataclass(frozen=True)
class Counter:
    identity: str
    scope: str
    read_ticks: Callable[[], int | float]
    joules_per_tick: float
    wrap_ticks: int | None = None

    def read(self) -> int | float:
        value = self.read_ticks()
        if not math.isfinite(value) or value < 0:
            raise RuntimeError(f"Invalid energy reading for {self.identity}")
        if self.wrap_ticks is not None and value > self.wrap_ticks:
            raise RuntimeError(f"Reading outside counter range for {self.identity}")
        return value

    def delta(self, start: int | float, end: int | float) -> float:
        # Keep hardware readings as integers until after subtraction.
        ticks = end - start
        if ticks < 0 and self.wrap_ticks is not None:
            ticks += self.wrap_ticks
        joules = ticks * self.joules_per_tick
        if not math.isfinite(joules) or joules <= 0:
            raise RuntimeError(
                f"Energy counter {self.identity} stalled or reset. "
                "Check the sensor and increase measurement duration."
            )
        return joules


class Meter:
    """One start/stop pair per completed workload, with a fixed set of domains."""

    def __init__(self, counters: dict[str, Counter]) -> None:
        self._counters = counters
        self._before: dict[str, int | float] | None = None

    def describe(self) -> dict[str, dict]:
        return {
            source: {
                "identity": counter.identity,
                "scope": counter.scope,
                "joules_per_tick": counter.joules_per_tick,
                "wrap_ticks": counter.wrap_ticks,
            }
            for source, counter in self._counters.items()
        }

    def _snapshot(self) -> dict[str, int | float]:
        return {key: counter.read() for key, counter in self._counters.items()}

    def start(self) -> None:
        if self._before is not None:
            raise RuntimeError("Energy measurement already in progress")
        self._before = self._snapshot()

    def stop(self) -> dict[str, float]:
        before = self._before
        if before is None:
            raise RuntimeError("Energy measurement has not started")
        self._before = None
        after = self._snapshot()
        return {
            key: counter.delta(before[key], after[key]) for key, counter in self._counters.items()
        }


def _text(path: Path) -> str:
    try:
        # Limit the size even if the configured file is wrong.
        with path.open(encoding="ascii") as stream:
            value = stream.read(256)
    except (OSError, UnicodeError) as error:
        raise RuntimeError(f"Cannot read {path}: {error}") from error
    if len(value) >= 256 or not value.strip():
        raise ValueError(f"Expected a single short value in {path}")
    return value.strip()


def _microjoules(path: Path) -> int:
    text = _text(path)
    if not text.isdecimal() or len(text) > 20:
        raise ValueError(f"Expected an unsigned microjoule count in {path}")
    return int(text)


def _file_counter(kind: str, path: Path) -> Counter:
    if kind == "wall":
        return Counter(str(path.resolve()), "wall", lambda: float(_text(path)), 1.0)

    if kind == "rapl":
        if path.name != "energy_uj":
            raise ValueError("RAPL requires a package energy_uj path")
        package = _text(path.with_name("name"))
        if not re.fullmatch(r"package-\d+", package):
            raise ValueError(f"Expected a RAPL package, got {package!r} in {path.parent}")
        limit = _microjoules(path.with_name("max_energy_range_uj"))
        if limit <= 0:
            raise ValueError(f"Invalid RAPL energy range in {path.parent}")
        return Counter(f"rapl:{package}", "cpu_package", lambda: _microjoules(path), 1e-6, limit)

    if not re.fullmatch(r"energy[1-9]\d*_input", path.name):
        raise ValueError("hwmon requires an energyN_input path")
    name_file = path.with_name("name")
    label_file = path.with_name(path.name.replace("_input", "_label"))
    driver = _text(name_file) if name_file.exists() else "hwmon"
    label = _text(label_file) if label_file.exists() else path.name
    return Counter(str(path.resolve()), f"{driver}/{label}", lambda: _microjoules(path), 1e-6)


# Vendor libraries stay initialized for the process lifetime, outside timed regions.
def _load(names: list[str]) -> ct.CDLL:
    for name in names:
        try:
            return ct.CDLL(name)
        except OSError:
            continue
    raise RuntimeError(f"Could not load a driver library from {names}")


def _call(lib: ct.CDLL, name: str, *args: object) -> None:
    """All used functions return a C status int and receive explicit ctypes values."""
    try:
        function = getattr(lib, name)
    except AttributeError as error:
        raise RuntimeError(f"Driver does not export {name}") from error
    status = function(*args)
    if status != 0:
        raise RuntimeError(f"{name} returned driver status {status}")


@cache
def _nvml() -> ct.CDLL:
    if sys.platform == "win32":
        program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        legacy = program_files / "NVIDIA Corporation" / "NVSMI" / "nvml.dll"
        lib = _load(["nvml.dll", str(legacy)])
    else:
        lib = _load(["libnvidia-ml.so.1"])
    _call(lib, "nvmlInit_v2")
    atexit.register(_call, lib, "nvmlShutdown")
    return lib


def _uuid(lib: ct.CDLL, handle: ct.c_void_p) -> str:
    result = ct.create_string_buffer(96)
    _call(lib, "nvmlDeviceGetUUID", handle, result, ct.c_uint(len(result)))
    return result.value.decode("ascii")


_PCI = re.compile(r"([0-9a-f]{4,8}):([0-9a-f]{2}):([01][0-9a-f])\.([0-7])", re.IGNORECASE)


def _nvml_counter(device: str) -> Counter:
    if re.fullmatch(r"GPU-[0-9a-fA-F-]{36}", device):
        lookup = "nvmlDeviceGetHandleByUUID"
    elif _PCI.fullmatch(device):
        lookup = "nvmlDeviceGetHandleByPciBusId_v2"
    else:
        raise ValueError("Expected NVML GPU UUID or PCI address such as 0000:01:00.0")

    lib = _nvml()
    handle = ct.c_void_p()
    _call(lib, lookup, ct.c_char_p(device.encode("ascii")), ct.byref(handle))
    identity = _uuid(lib, handle)

    def read() -> int:
        energy = ct.c_ulonglong()
        _call(lib, "nvmlDeviceGetTotalEnergyConsumption", handle, ct.byref(energy))
        return energy.value

    return Counter(identity, "nvidia_gpu", read, 1e-3)


@cache
def _amdsmi() -> ct.CDLL:
    if sys.platform != "linux" or sys.byteorder != "little":
        raise RuntimeError("This AMD SMI adapter requires little-endian Linux")
    soname = find_library("amd_smi") or "libamd_smi.so"
    lib = _load([soname, "/opt/rocm/lib/libamd_smi.so"])
    init_amd_gpus = 1 << 1
    _call(lib, "amdsmi_init", ct.c_uint64(init_amd_gpus))
    atexit.register(_call, lib, "amdsmi_shut_down")
    return lib


def _amdsmi_counter(device: str) -> Counter:
    match = _PCI.fullmatch(device)
    if not match:
        raise ValueError("Expected AMD GPU PCI address such as 0000:03:00.0")

    # amdsmi_bdf_t.as_uint on little-endian Linux has a 3-bit function field.
    domain, bus, slot, function = (int(field, 16) for field in match.groups())
    packed = (domain << 16) | (bus << 8) | (slot << 3) | function
    identity = f"{domain:04x}:{bus:02x}:{slot:02x}.{function}"

    lib = _amdsmi()
    handle = ct.c_void_p()
    _call(lib, "amdsmi_get_processor_handle_from_bdf", ct.c_uint64(packed), ct.byref(handle))

    def sample() -> tuple[int, float]:
        count = ct.c_uint64()
        resolution = ct.c_float()
        timestamp = ct.c_uint64()
        _call(
            lib,
            "amdsmi_get_energy_count",
            handle,
            ct.byref(count),
            ct.byref(resolution),
            ct.byref(timestamp),
        )
        return count.value, resolution.value

    _, scale = sample()
    if not math.isfinite(scale) or scale <= 0:
        raise RuntimeError(f"Invalid AMD SMI energy resolution for {device}")

    def read() -> int:
        count, resolution = sample()
        if resolution != scale:
            raise RuntimeError(f"AMD SMI energy resolution changed for {device}")
        return count

    return Counter(identity, "amd_gpu", read, scale * 1e-6)


def _counter(source: str) -> Counter:
    kind, _, target = source.partition(":")
    if not target:
        raise ValueError(f"Missing counter target in {source!r}")
    if kind in {"rapl", "hwmon", "wall"}:
        return _file_counter(kind, Path(target))
    if kind == "nvml":
        return _nvml_counter(target)
    if kind == "amdsmi":
        return _amdsmi_counter(target)
    raise ValueError(f"Unknown energy counter type {kind!r}")


def create_meter(sources: list[str]) -> Meter:
    if not isinstance(sources, list) or not all(isinstance(s, str) for s in sources):
        raise ValueError("Energy sources must be a list of strings")
    if len(sources) > 1 and any(s.startswith("wall:") for s in sources):
        raise ValueError("Measure wall energy separately to avoid double counting")

    counters: dict[str, Counter] = {}
    identities: set[str] = set()
    for source in sources:
        counter = _counter(source)
        counter.read()  # Fail before the experiment if the sensor is inaccessible.
        if counter.identity in identities:
            raise ValueError(f"Duplicate energy domain: {source}")
        identities.add(counter.identity)
        counters[source] = counter

    hwmon_paths = [
        Path(counter.identity) for key, counter in counters.items() if key.startswith("hwmon:")
    ]
    for counter in counters.values():
        if counter.scope != "amd_gpu":
            continue
        if any(counter.identity in path.parts for path in hwmon_paths):
            raise ValueError(f"Overlapping AMD SMI and hwmon sources for {counter.identity}")
    return Meter(counters)


def _linux_candidates() -> Iterator[str]:
    for path in sorted(Path("/sys/class/powercap").glob("*rapl*:[0-9]*/energy_uj")):
        if path.parent.name.count(":") == 1:
            yield f"rapl:{path}"
    for path in sorted(Path("/sys/class/hwmon").glob("hwmon*/energy*_input")):
        yield f"hwmon:{path}"
    for path in sorted(Path("/sys/class/drm").glob("card[0-9]*/device")):
        if not re.fullmatch(r"card\d+", path.parent.name):
            continue
        vendor = path / "vendor"
        if vendor.exists() and _text(vendor) == "0x1002":
            yield f"amdsmi:{path.resolve().name}"


def _nvml_candidates() -> Iterator[str]:
    lib = _nvml()
    count = ct.c_uint()
    _call(lib, "nvmlDeviceGetCount_v2", ct.byref(count))
    for index in range(count.value):
        handle = ct.c_void_p()
        _call(lib, "nvmlDeviceGetHandleByIndex_v2", ct.c_uint(index), ct.byref(handle))
        yield f"nvml:{_uuid(lib, handle)}"


def discover() -> dict[str, list[str]]:
    """Probe individual counters without selecting or summing them automatically."""
    sources = []
    warnings = []
    providers = [_nvml_candidates]
    if sys.platform == "linux":
        providers.append(_linux_candidates)
    for provider in providers:
        try:
            for candidate in provider():
                try:
                    create_meter([candidate])
                except (RuntimeError, ValueError) as error:
                    warnings.append(f"{candidate}: {error}")
                else:
                    sources.append(candidate)
        except (RuntimeError, ValueError, OSError) as error:
            warnings.append(str(error))
    return {"sources": sources, "warnings": warnings}
