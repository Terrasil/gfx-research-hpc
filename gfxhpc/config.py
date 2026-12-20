"""A strict TOML schema. An unknown option should never silently change a run."""

from __future__ import annotations

import math
import re
import tomllib
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from hiphpclib.native import BACKENDS

from .planning import Device as Device
from .planning import Plan as Plan
from .scenes import Scene, load_scene

SCENES = ("open", "cluster", "corridor")
ALGORITHMS = ("ao", "path")
STRATEGIES = ("grid", "pilot", "random", "transfer")
OBJECTIVES = ("time_ms", "energy_j", "rmse")


@dataclass(frozen=True)
class Candidate:
    id: str
    samples: int
    depth: int
    plan: Plan
    sample_offset: int = 0

    def __post_init__(self) -> None:
        checked_int(self.samples, "samples", 1048576)
        checked_int(self.sample_offset, "sample_offset", 1048576 - self.samples, 0)


@dataclass(frozen=True)
class Frame:
    algorithm: str
    scene: str | Scene
    width: int
    height: int

    @property
    def scene_name(self) -> str:
        return self.scene if isinstance(self.scene, str) else self.scene.name

    @property
    def scene_key(self) -> str:
        return self.scene if isinstance(self.scene, str) else self.scene.sha256


@dataclass(frozen=True)
class Workload(Frame):
    seed: int
    samples: tuple[int, ...]
    depths: tuple[int, ...]
    reference_samples: int
    reference_depth: int
    reference_seed: int
    reference_threads: int


@dataclass(frozen=True)
class Measurement:
    repeats: int
    warmup: int
    batch: int
    sources: tuple[str, ...]
    profile: str
    save_linear: bool


@dataclass(frozen=True)
class Search:
    strategy: str
    objectives: tuple[str, ...]
    max_rmse: float
    keep: int
    pilot_rows: int
    pilot_repeats: int
    order_seed: int


@dataclass(frozen=True)
class Cluster:
    size: int = 1
    distinct_hosts: bool = False


@dataclass(frozen=True)
class RenderConfig:
    cluster: Cluster
    plan: Plan


@dataclass(frozen=True)
class Experiment:
    name: str
    workload: Workload
    measurement: Measurement
    search: Search
    plans: tuple[Plan, ...]
    cluster: Cluster = Cluster()

    def candidates(self) -> list[Candidate]:
        combinations = product(self.workload.samples, self.workload.depths, self.plans)
        return [
            Candidate(f"c{number:03d}", samples, depth, plan)
            for number, (samples, depth, plan) in enumerate(combinations, start=1)
        ]


def _check_keys(table: dict, required: str, optional: str = "") -> None:
    if not isinstance(table, dict):
        raise ValueError("Expected a TOML table")
    missing = set(required.split()) - set(table)
    extra = set(table) - set(required.split()) - set(optional.split())
    if missing or extra:
        raise ValueError(f"TOML keys missing: {sorted(missing)}, unknown: {sorted(extra)}")


def checked_int(value: int, name: str, high: int, low: int = 1) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in [{low}, {high}]")
    return value


def _label(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or not value[0].isalnum():
        raise ValueError("Names must begin with a letter or digit")
    if len(value) > 160 or not value.isprintable():
        raise ValueError("Name too long or contains control characters")
    return value


def _values(values: list, item_type: type, allow_empty: bool = False) -> tuple:
    if not isinstance(values, list) or not all(type(v) is item_type for v in values):
        raise ValueError(f"Expected a list of {item_type.__name__} values")
    if (not values and not allow_empty) or len(values) != len(set(values)):
        raise ValueError(f"Empty or duplicated values: {values}")
    return tuple(values)


def resolve_scene(value: str | Path | Scene, base: Path = Path(".")) -> str | Scene:
    if isinstance(value, Scene):
        return value
    if isinstance(value, str) and value in SCENES:
        return value
    if not isinstance(value, (str, Path)) or Path(value).suffix.lower() != ".toml":
        raise ValueError(f"Choose a built-in scene {SCENES} or a scene TOML file")
    return load_scene(base / value)


def _workload(data: dict, base: Path) -> Workload:
    _check_keys(
        data,
        "algorithm scene width height seed samples depths reference_samples "
        "reference_depth reference_seed reference_threads",
    )
    if data["algorithm"] not in ALGORITHMS:
        raise ValueError(f"Choose an algorithm from {ALGORITHMS}")
    scene = resolve_scene(data["scene"], base)
    samples = _values(data["samples"], int)
    depths = _values(data["depths"], int)
    for count in samples:
        checked_int(count, "samples", 1048575)
    for depth in depths:
        checked_int(depth, "depth", 64)
    checked_int(data["reference_samples"], "reference_samples", 1048576, max(samples) + 1)
    checked_int(data["reference_depth"], "reference_depth", 64, max(depths))
    checked_int(data["reference_threads"], "reference_threads", 1024)
    for key in ("seed", "reference_seed"):
        checked_int(data[key], key, 2**32 - 1, 0)
    if data["seed"] == data["reference_seed"]:
        raise ValueError("The reference needs an independent seed")
    if data["algorithm"] == "ao" and (depths != (1,) or data["reference_depth"] != 1):
        raise ValueError("AO uses depths = [1] and reference_depth = 1")
    checked_int(data["width"], "width", 16384)
    checked_int(data["height"], "height", 16384, 2)
    return Workload(**{**data, "scene": scene, "samples": samples, "depths": depths})


def _cluster(data: dict) -> Cluster:
    _check_keys(data, "size", "distinct_hosts")
    size = checked_int(data["size"], "cluster.size", 2**31 - 1)
    distinct_hosts = data.get("distinct_hosts", False)
    if type(distinct_hosts) is not bool:
        raise ValueError("cluster.distinct_hosts must be true or false")
    return Cluster(size, distinct_hosts)


def sources_by_rank(config: Experiment) -> dict[int, list[str]]:
    """Split domain labels before opening local counters, including idle ranks."""
    return split_sources(config.cluster.size, config.measurement.sources)


def split_sources(size: int, labels: tuple[str, ...]) -> dict[int, list[str]]:
    """Require complete, disjoint counter labels when metering distributed work."""
    groups = {rank: [] for rank in range(size)}
    for source in labels:
        rank = 0
        local = source
        if size > 1:
            match = re.fullmatch(r"r(0|[1-9][0-9]*)/(.+)", source)
            if not match:
                raise ValueError(f"Expected a rank prefix such as r0/ in {source!r}")
            rank = checked_int(int(match[1]), "source rank", size - 1, 0)
            local = match[2]
        kind, _, target = local.partition(":")
        if kind not in {"rapl", "hwmon", "wall", "nvml", "amdsmi"} or not target.strip():
            raise ValueError(f"Invalid energy counter {source!r}")
        if local in groups[rank]:
            raise ValueError(f"Repeated energy source {source!r}")
        groups[rank].append(local)

    for rank, sources in groups.items():
        if labels and not sources:
            raise ValueError(f"Missing energy sources for rank {rank}")
        if len(sources) > 1 and any(spec.startswith("wall:") for spec in sources):
            raise ValueError(f"Wall energy must be measured separately on rank {rank}")
    return groups


def _device(data: dict, cluster: Cluster) -> Device:
    if not isinstance(data, dict) or data.get("backend") not in BACKENDS:
        raise ValueError(f"Device backend must be one of {BACKENDS}")
    cpu = data["backend"] == "cpu"
    tuning = "threads" if cpu else "block"
    _check_keys(data, f"backend {tuning}", "rank weight" if cpu else "rank weight index")
    return Device(
        data["backend"],
        checked_int(data.get("index", 0), "index", 1023, 0),
        checked_int(data[tuning], tuning, 1024),
        checked_int(data.get("weight", 1), "weight", 1000000),
        checked_int(data.get("rank", 0), "device rank", cluster.size - 1, 0),
    )


def _plan(data: dict, cluster: Cluster) -> Plan:
    _check_keys(data, "name devices")
    if not isinstance(data["devices"], list) or not data["devices"]:
        raise ValueError("A plan needs a non-empty list of devices")
    devices = tuple(_device(device, cluster) for device in data["devices"])
    keys = {device.key for device in devices}
    if len(keys) != len(devices):
        raise ValueError("A device can occur only once per plan")
    return Plan(_label(data["name"]), devices)


def _plans(data: list, cluster: Cluster) -> tuple[Plan, ...]:
    if not isinstance(data, list) or not data:
        raise ValueError("At least one [[plans]] section is required")
    plans = tuple(_plan(plan, cluster) for plan in data)
    _values([plan.name for plan in plans], str)

    # Rank zero can be dedicated to the reference and coordination.
    backends: dict[int, set[str]] = {0: set()}
    for plan in plans:
        for device in plan.devices:
            backends.setdefault(device.rank, set()).add(device.backend)
    if len(backends) != cluster.size:
        raise ValueError("All nonzero ranks must participate in at least one plan")
    for rank, choices in backends.items():
        if {"cuda", "nvidia"} <= choices:
            raise ValueError(f"Use either native CUDA or HIP for NVIDIA on rank {rank}")
    return plans


def load_config(path: Path, strategy: str | None = None) -> Experiment:
    data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    _check_keys(data, "name workload measurement search plans", "cluster")
    cluster = _cluster(data["cluster"]) if "cluster" in data else Cluster()
    workload = _workload(data["workload"], path.parent)
    measure = data["measurement"]
    _check_keys(measure, "repeats warmup batch sources profile save_linear")
    checked_int(measure["repeats"], "repeats", 10000)
    checked_int(measure["warmup"], "warmup", 100, 0)
    checked_int(measure["batch"], "batch", 100000)
    if type(measure["save_linear"]) is not bool:
        raise ValueError("save_linear must be true or false")
    _label(measure["profile"])
    sources = _values(measure["sources"], str, allow_empty=True)
    measurement = Measurement(**{**measure, "sources": sources})

    plans = _plans(data["plans"], cluster)

    search = data["search"]
    _check_keys(search, "strategy objectives max_rmse keep pilot_rows pilot_repeats order_seed")
    if strategy is not None:
        search["strategy"] = strategy
    if search["strategy"] not in STRATEGIES:
        raise ValueError(f"Unknown strategy, expected one of {STRATEGIES}")
    objectives = _values(search["objectives"], str)
    if not set(objectives).issubset(OBJECTIVES):
        raise ValueError(f"Unknown objective, expected a subset of {OBJECTIVES}")
    if "energy_j" in objectives and not sources:
        raise ValueError("energy_j requires explicit measurement.sources")
    limit = search["max_rmse"]
    if type(limit) not in (int, float) or not math.isfinite(limit) or limit < 0:
        raise ValueError("max_rmse must be finite and non-negative")
    count = len(workload.samples) * len(workload.depths) * len(plans)
    checked_int(search["keep"], "keep", count)
    checked_int(search["order_seed"], "order_seed", 2**32 - 1, 0)
    checked_int(search["pilot_repeats"], "pilot_repeats", 10000)
    largest_plan = max(len(plan.devices) for plan in plans)
    checked_int(search["pilot_rows"], "pilot_rows", workload.height - 1, largest_plan)
    options = Search(**{**search, "objectives": objectives})
    config = Experiment(_label(data["name"]), workload, measurement, options, plans, cluster)
    sources_by_rank(config)
    return config
