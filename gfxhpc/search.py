"""Transparent search baselines, with all objectives minimized."""

from __future__ import annotations

import math
import random
from statistics import median

from hiphpclib.pareto import dominates as dominates
from hiphpclib.pareto import front as front

from .config import Candidate, Search


def pilot_positions(height: int, count: int, seed: int) -> list[int]:
    """One uniformly drawn row from each disjoint horizontal stratum."""
    rng = random.Random(seed)
    return [rng.randrange(i * height // count, (i + 1) * height // count) for i in range(count)]


def summarize(candidate: Candidate, trials: list[dict], error: float, limit: float) -> dict:
    times = [trial["time_ms"] for trial in trials]
    energies = [trial["energy_j"] for trial in trials]
    middle = median(times)
    return {
        "id": candidate.id,
        "plan": candidate.plan.name,
        "samples": candidate.samples,
        "depth": candidate.depth,
        "time_ms": middle,
        "mad_ms": median(abs(value - middle) for value in times),
        "energy_j": median(energies) if energies[0] is not None else None,
        "rmse": error,
        "feasible": error <= limit,
        "pareto": False,
        "preview": f"images/{candidate.id}.png",
    }


def mark_pareto(rows: list[dict], objectives: tuple[str, ...]) -> None:
    feasible = [row for row in rows if row["feasible"]]
    for row in front(feasible, objectives):
        row["pareto"] = True


def _diverse(layer: list[dict], objectives: tuple[str, ...], count: int) -> list[dict]:
    """Retain objective minima, then maximize distance to the chosen points."""
    order = [sorted(layer, key=lambda row: (row[key], row["id"])) for key in objectives]
    selected = []
    for ranking in order:
        if len(selected) < count and ranking[0] not in selected:
            selected.append(ranking[0])
    ranges = [
        ranking[-1][key] - ranking[0][key] for ranking, key in zip(order, objectives, strict=True)
    ]

    def distance(left: dict, right: dict) -> float:
        return math.fsum(
            ((left[key] - right[key]) / span) ** 2
            for key, span in zip(objectives, ranges, strict=True)
            if span > 0
        )

    while len(selected) < count:
        remaining = [row for row in layer if row not in selected]
        farthest = max(remaining, key=lambda row: min(distance(row, other) for other in selected))
        selected.append(farthest)
    return selected


def shortlist(rows: list[dict], search: Search) -> list[str]:
    """Select by feasible Pareto layers. Fill spare slots by smallest violation."""
    feasible = [row for row in rows if row["feasible"]]
    chosen = []
    while feasible and len(chosen) < search.keep:
        layer = front(feasible, search.objectives)
        slots = search.keep - len(chosen)
        if len(layer) > slots:
            layer = _diverse(layer, search.objectives, slots)
        chosen.extend(layer)
        feasible = [row for row in feasible if row not in layer]
    excluded = [row for row in rows if not row["feasible"]]
    excluded.sort(key=lambda row: (row["rmse"], row["time_ms"], row["id"]))
    chosen.extend(excluded[: search.keep - len(chosen)])
    return [row["id"] for row in chosen]
