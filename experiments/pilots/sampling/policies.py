"""Offline replay of policies. Selection functions never receive a test reference."""
from __future__ import annotations

from dataclasses import dataclass
from math import sqrt
from time import perf_counter_ns

import numpy as np

from .run import BUDGETS, DEPTHS


@dataclass
class Sample:
    image: np.ndarray
    ms: float


@dataclass
class Decision:
    depth: int
    count: int
    predicted: float | None = None
    overhead_ms: float = 0.
    compute_ms: float | None = None
    factor: float | None = None


def mse(a, b):
    return float(np.mean((a - b) ** 2))


def calibrate(history, target):
    family = history[target]["family"]
    source = [record for record in history.values() if record["family"] != family]
    examples = [row for record in source for row in record["records"]
                if row["method"] == "reuse"]
    ratios = [row["rmse"] / row["forecast"] for row in examples]
    cost = sum(row["ms"] for row in examples) + sum(r["ref_ms"] for r in source)
    return float(np.quantile(ratios, 0.90)), cost, len(examples)


def same_camera(record, limit):
    rows = [r for r in record["records"] if r["method"].startswith("fixed")]
    cost = record["ref_ms"] + sum(r["ms"] for r in rows)
    for count in BUDGETS:
        errors = [r["rmse"] for r in rows if r["method"] == f"fixed-{count}"]
        if max(errors) <= limit:
            return Decision(3, count, max(errors)), cost
    return Decision(3, BUDGETS[-1], max(errors)), cost


def estimate_probe(probes, depths, limit, paired):
    """Estimate noise from two 2-spp halves. Additional paired depths estimate bias."""
    start = perf_counter_ns()
    needed = set(depths)
    if paired:
        needed.add(6)
    probe_ms = sum(probes[d, offset].ms for d in needed for offset in (0, 2))
    predictions = []
    for d in depths:
        a, b = probes[d, 0], probes[d, 2]
        variance = mse(a.image, b.image)
        bias2 = 0.
        if paired and d != 6:
            da = probes[6, 0].image - a.image
            db = probes[6, 2].image - b.image
            bias2 = max(0., float(np.mean(da * db)))
        for n in BUDGETS:
            predicted = sqrt(variance / n + bias2)
            ms = (a.ms + b.ms) * n / 4
            predictions.append((predicted, ms, d, n))
    eligible = [row for row in predictions if row[0] <= limit]
    if eligible:
        error, _, d, n = min(eligible, key=lambda x: (x[1], x[0]))
    else:
        error, _, d, n = min(predictions)
    return Decision(d, n, error, probe_ms + (perf_counter_ns() - start) / 1e6)


def keep_samples(parts, factor, limit):
    """Replay only the used prefix of the measured 2,2,4,8,16 spp stream."""
    start = perf_counter_ns()
    variance = mse(parts[0].image, parts[2].image)
    n = 4
    image = (parts[0].image + parts[2].image) / 2
    measured = parts[0].ms + parts[2].ms
    while n < BUDGETS[-1] and factor * sqrt(variance / n) > limit:
        measured += parts[n].ms
        image = (image + parts[n].image) / 2
        n *= 2
    choice = Decision(3, n, factor * sqrt(variance / n),
                      (perf_counter_ns() - start) / 1e6, measured, factor)
    return choice, image


def choose(probes, parts, limit, factor, same):
    """Policy decisions use only historical settings or current probes."""
    for n in BUDGETS:
        yield f"fixed-{n}", Decision(3, n), None
    yield "probe-d3", estimate_probe(probes, (3,), limit, False), None
    yield "probe-d3-bias", estimate_probe(probes, (3,), limit, True), None
    yield "probe-joint", estimate_probe(probes, DEPTHS, limit, True), None
    for name, margin in (("reuse", 1.), ("reuse-20", 1.20), ("transfer", factor)):
        decision, result = keep_samples(parts, margin, limit)
        yield name, decision, result
    yield "same-camera", same, None
    decision, result = double_until(parts, limit)
    yield "adaptive", decision, result


def double_until(parts, limit):
    """Additional comparator: recompute the noise after every doubling."""
    start = perf_counter_ns()
    first = parts[0].image
    measured = parts[0].ms
    for n in BUDGETS:
        second = parts[n // 2]
        measured += second.ms
        estimate = .5 * sqrt(mse(first, second.image))
        first = (first + second.image) / 2
        if estimate <= limit:
            break
    decision = Decision(3, n, estimate, (perf_counter_ns() - start) / 1e6, measured)
    return decision, first
