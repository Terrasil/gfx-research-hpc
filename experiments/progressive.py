"""Full-frame sampling policies. Audit images never enter the decision API."""

from __future__ import annotations

import math
from array import array
from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter_ns

from gfxhpc.images import PIXEL_BYTES, rmse

# Draw a contiguous range [offset, offset + count) of one pixel sample stream.
Draw = Callable[[int, int], bytes]


@dataclass(frozen=True)
class Decision:
    image: bytes
    spp: int
    prediction: float | None = None
    pilot_error: float | None = None
    selection_ms: float = 0.0


def merge(first: bytes, second: bytes, first_n: int, second_n: int) -> bytes:
    """Combine two disjoint estimates of the same integral, weighted by sample count."""
    if first_n <= 0 or second_n <= 0:
        raise ValueError("Both batches must be nonempty")
    if len(first) != len(second) or not first or len(first) % PIXEL_BYTES:
        raise ValueError("Expected equally sized RGB32F frames")
    left = memoryview(first).cast("f")
    right = memoryview(second).cast("f")
    weight = first_n / (first_n + second_n)
    other = 1.0 - weight
    values = (a * weight + b * other for a, b in zip(left, right, strict=True))
    return array("f", values).tobytes()


def forecast(noise: float, pilot: int, maximum: int, limit: float) -> tuple[int, float]:
    """Use the inverse square-root sampling law as a prediction, never a guarantee."""
    if not math.isfinite(noise) or noise < 0 or not math.isfinite(limit) or limit <= 0:
        raise ValueError("Invalid error estimate or threshold")
    samples = pilot
    if pilot < 2 or pilot % 2 or maximum < pilot:
        raise ValueError("Invalid pilot or sample cap")
    while samples < maximum and noise * math.sqrt(pilot / samples) > limit:
        samples = min(2 * samples, maximum)
    return samples, noise * math.sqrt(pilot / samples)


def execute(
    method: str, draw: Draw, pilot: int, maximum: int, limit: float
) -> Decision:
    """Return one delivered image, including a best effort image at the cap."""
    if method.startswith("fixed-"):
        samples = int(method.removeprefix("fixed-"))
        return Decision(draw(0, samples), samples)
    if method not in {"restart", "reuse", "adaptive"}:
        raise ValueError(f"Unknown strategy {method!r}")

    started = perf_counter_ns()
    half = pilot // 2
    first = draw(0, half)
    second = draw(half, half)
    initial = rmse(first, second) * 0.5
    if method == "adaptive":
        # At each step compare two non-overlapping, equally sized halves.
        samples = pilot
        estimate = initial
        image = merge(first, second, half, half)
        while estimate > limit and samples < maximum:
            more = draw(samples, samples)
            estimate = rmse(image, more) * 0.5
            image = merge(image, more, samples, samples)
            samples *= 2
        elapsed = (perf_counter_ns() - started) / 1e6
        return Decision(image, samples, estimate, initial, elapsed)

    samples, estimate = forecast(initial, pilot, maximum, limit)
    elapsed = (perf_counter_ns() - started) / 1e6
    if method == "restart":
        # Matched ablation: same decision and same final sample IDs, no reuse.
        image = draw(0, samples)
    else:
        image = merge(first, second, half, half)
        if samples > pilot:
            more = draw(pilot, samples - pilot)
            image = merge(image, more, pilot, samples - pilot)
    return Decision(image, samples, estimate, initial, elapsed)
