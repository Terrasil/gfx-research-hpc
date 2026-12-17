"""One image, one device plan, no reference or parameter sweep."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from pathlib import Path

from .build import BACKENDS
from .config import (
    ALGORITHMS,
    Candidate,
    Cluster,
    Device,
    Frame,
    Plan,
    RenderConfig,
    checked_int,
    resolve_scene,
)
from .execution import Session, pool_for
from .images import preview
from .scenes import Scene


@dataclass(frozen=True)
class Image:
    width: int
    height: int
    pixels: bytes = field(repr=False)
    time_ms: float
    row_counts: dict[str, int]
    load_ms: float
    prepare_ms: float

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.pixels).hexdigest()

    def save(self, path: str | Path) -> None:
        """Write a display PNG or little-endian linear RGB32F with no header."""
        destination = Path(path)
        extension = destination.suffix.lower()
        if extension not in {".png", ".rgb32f"}:
            raise ValueError("Choose .png or .rgb32f for the output")
        destination.parent.mkdir(exist_ok=True, parents=True)
        if extension == ".png":
            preview(destination, self.width, self.height, self.pixels)
        else:
            destination.write_bytes(self.pixels)


def uniform_plan(
    size: int,
    backend: str = "cpu",
    *,
    threads: int | None = None,
    block: int | None = None,
    index: int | None = None,
) -> Plan:
    """Use one device of the same kind on every MPI rank."""
    if backend == "cpu":
        if index is not None or block is not None:
            raise ValueError("--index and --block are GPU options")
        tuning = 4 if threads is None else threads
    else:
        if threads is not None:
            raise ValueError("--threads applies to CPU rendering only")
        tuning = 128 if block is None else block
    index = 0 if index is None else index
    devices = tuple(Device(backend, index, tuning, 1, rank) for rank in range(size))
    return Plan(backend, devices)


def _validate_plan(plan: Plan, size: int) -> None:
    if not plan.devices or len({d.key for d in plan.devices}) != len(plan.devices):
        raise ValueError("A plan needs one or more distinct devices")
    backends: dict[int, set[str]] = {}
    for device in plan.devices:
        if device.backend not in BACKENDS:
            raise ValueError(f"Unknown backend {device.backend!r}")
        checked_int(device.rank, "rank", size - 1, 0)
        checked_int(device.index, "index", 0 if device.backend == "cpu" else 1023, 0)
        checked_int(device.tuning, "threads or block size", 1024)
        checked_int(device.weight, "weight", 1000000)
        choices = backends.setdefault(device.rank, set())
        choices.add(device.backend)
        if {"nvidia", "cuda"} <= choices:
            raise ValueError("Choose one NVIDIA backend per rank")


def render(
    scene: str | Path | Scene,
    *,
    width: int = 640,
    height: int = 360,
    samples: int = 16,
    depth: int | None = None,
    algorithm: str = "path",
    seed: int = 514,
    plan: Plan | None = None,
    session: Session | None = None,
) -> Image:
    """Render a scene locally or from the MPI coordinator and return linear RGB."""
    if algorithm not in ALGORITHMS:
        raise ValueError(f"Choose an algorithm from {ALGORITHMS}")
    if depth is None:
        depth = 1 if algorithm == "ao" else 4
    checked_int(width, "width", 16384)
    checked_int(height, "height", 16384)
    checked_int(samples, "samples", 1048576)
    checked_int(seed, "seed", 2**32 - 1, 0)
    checked_int(depth, "depth", 1 if algorithm == "ao" else 64)

    size = session.size if session else 1
    plan = plan or uniform_plan(size)
    _validate_plan(plan, size)
    started = time.perf_counter_ns()
    frame = Frame(algorithm, resolve_scene(scene), width, height)
    load_ms = (time.perf_counter_ns() - started) / 1e6
    candidate = Candidate("image", samples, depth, plan)
    config = RenderConfig(Cluster(size), plan)
    with pool_for(config, session) as pool:
        pool.open((config.plan,))
        started = time.perf_counter_ns()
        pool.prepare(frame, candidate, list(range(height)), seed)
        prepare_ms = (time.perf_counter_ns() - started) / 1e6
        timing = pool.render(1)
        return Image(
            width,
            height,
            bytes(pool.image()),
            timing.batch_ms,
            pool.row_counts,
            load_ms,
            prepare_ms,
        )
