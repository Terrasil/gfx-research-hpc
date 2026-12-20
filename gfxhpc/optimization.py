"""Measure arbitrary Python evaluations and select a constrained Pareto front."""

from __future__ import annotations

import math
import socket
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from statistics import median
from typing import TYPE_CHECKING, Generic, TypeVar

from hiphpclib import map_tasks

from .pareto import front

if TYPE_CHECKING:
    from hiphpclib.mpi import MpiSession

T = TypeVar("T")
Metrics = dict[str, float]


@dataclass(frozen=True)
class Evaluation(Generic[T]):
    item: T
    host: str
    trials: tuple[Metrics, ...]
    metrics: Metrics
    feasible: bool
    pareto: bool


def _metrics(values: Mapping[str, float]) -> Metrics:
    if not isinstance(values, Mapping):
        raise ValueError("Expected a mapping of metric names to numeric values")
    result = {}
    for key, value in values.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("Metric names must be nonempty strings")
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(f"{key} must be finite and numeric")
        result[key] = float(value)
    return result


def _measure(
    item: T,
    *,
    evaluate: Callable[[T], Mapping[str, float]],
    repeats: int,
    warmup: int,
) -> tuple[str, tuple[Metrics, ...]]:
    for _ in range(warmup):
        evaluate(item)

    trials = []
    for _ in range(repeats):
        start = time.perf_counter_ns()
        values = evaluate(item)
        elapsed = (time.perf_counter_ns() - start) / 1e6
        trial = _metrics(values)
        if "time_ms" in trial:
            raise ValueError("time_ms is measured by the experiment")
        trial["time_ms"] = elapsed
        trials.append(trial)
    return socket.gethostname(), tuple(trials)


def optimize(
    evaluate: Callable[[T], Mapping[str, float]],
    items: Iterable[T],
    *,
    objectives: Mapping[str, str],
    limits: Mapping[str, float] | None = None,
    repeats: int = 3,
    warmup: int = 0,
    workers: int = 1,
    session: MpiSession | None = None,
    weights: Sequence[int] | None = None,
) -> list[Evaluation[T]]:
    """Evaluate every candidate, enforce upper limits and preserve tied Pareto points.

    Each task runs all repeats on one worker. Objective directions are "min" or
    "max". Limits and Pareto selection use medians over the measured trials.
    """
    if not callable(evaluate):
        raise TypeError("evaluate must be callable")
    if type(repeats) is not int or repeats < 1 or type(warmup) is not int or warmup < 0:
        raise ValueError("Use integer repeats >= 1 and warmup >= 0")
    if not isinstance(objectives, Mapping) or not objectives:
        raise ValueError("Specify at least one objective")
    for name, direction in objectives.items():
        if not isinstance(name, str) or not name.strip() or direction not in ("min", "max"):
            raise ValueError('Objectives map metric names to "min" or "max"')
    bounds = _metrics(limits) if limits is not None else {}
    candidates = list(items)
    if not candidates:
        raise ValueError("Provide at least one candidate")

    measure = partial(_measure, evaluate=evaluate, repeats=repeats, warmup=warmup)
    observations = map_tasks(measure, candidates, workers=workers, session=session, weights=weights)
    keys = observations[0][1][0].keys()
    missing = (set(objectives) | set(bounds)) - keys
    if missing:
        raise ValueError(f"Unknown metrics: {sorted(missing)}")

    summaries = []
    feasible = {}
    for index, (_, trials) in enumerate(observations):
        if any(trial.keys() != keys for trial in trials):
            raise ValueError("Each evaluation must return the same metric names")
        metrics = {key: median(trial[key] for trial in trials) for key in keys}
        summaries.append(metrics)
        if all(metrics[key] <= bound for key, bound in bounds.items()):
            # Normalize directions only for comparison. Preserve the reported units.
            feasible[index] = {
                name: metrics[name] if direction == "min" else -metrics[name]
                for name, direction in objectives.items()
            }

    best = front(list(feasible.values()), tuple(objectives))
    results = []
    for index, (host, trials) in enumerate(observations):
        results.append(
            Evaluation(
                item=candidates[index],
                host=host,
                trials=trials,
                metrics=summaries[index],
                feasible=index in feasible,
                pareto=index in feasible and feasible[index] in best,
            )
        )
    return results
