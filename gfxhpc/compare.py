"""Compare search strategies using one grid as the common scoring table."""

import json
import math
from pathlib import Path

_CONDITIONS = (
    "comparison_key",
    "algorithm",
    "scene",
    "width",
    "height",
    "max_rmse",
    "objectives",
    "sources",
    "repeats",
)
_COSTS = ("search_time_s", "measured_time_s", "measured_energy_j")
_ROW_FIELDS = {
    "id",
    "plan",
    "samples",
    "depth",
    "time_ms",
    "energy_j",
    "feasible",
    "pareto",
}


def _positive(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _load(directory: Path) -> tuple[dict, dict[str, dict]]:
    path = directory / "summary.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    required = {*_CONDITIONS, *_COSTS, "rows", "strategy"}
    if not isinstance(data, dict) or not required.issubset(data):
        raise ValueError(f"Incomplete summary in {path}")
    if not data["comparison_key"] or not data["rows"]:
        raise ValueError(f"Missing comparison key or full runs in {path}")

    metered = bool(data["sources"])
    for field in _COSTS:
        if field == "measured_energy_j" and not metered:
            if data[field] is not None:
                raise ValueError(f"Unexpected energy total without a source in {path}")
        elif not _positive(data[field]):
            raise ValueError(f"Invalid {field} in {path}")

    indexed = {}
    for row in data["rows"]:
        if not isinstance(row, dict) or not _ROW_FIELDS.issubset(row):
            raise ValueError(f"Incomplete row in {path}")
        candidate = row["id"]
        if not isinstance(candidate, str) or not candidate:
            raise ValueError(f"Invalid candidate ID in {path}")
        if candidate in indexed:
            raise ValueError(f"Duplicate candidate {candidate} in {path}")
        if any(type(row[flag]) is not bool for flag in ("feasible", "pareto")):
            raise ValueError(f"Invalid flags for {candidate} in {path}")
        if not _positive(row["time_ms"]):
            raise ValueError(f"Invalid time for {candidate} in {path}")
        if metered and not _positive(row["energy_j"]):
            raise ValueError(f"Invalid energy for {candidate} in {path}")
        if not metered and row["energy_j"] is not None:
            raise ValueError(f"Unexpected energy without a source in {path}")
        indexed[candidate] = row
    return data, indexed


def _cost(grid: float | None, alternative: float | None) -> dict:
    ratio = None
    if grid and alternative is not None:
        ratio = alternative / grid
    return {"grid": grid, "alternative": alternative, "alternative_over_grid": ratio}


def _score(grid: dict[str, dict], alternative: dict[str, dict], metric: str) -> dict:
    """Distinguish a missed configuration from a noisy choice among retained ones."""

    def best(table: dict[str, dict]) -> str | None:
        feasible = (key for key, row in table.items() if row["feasible"])
        return min(feasible, key=lambda key: (table[key][metric], key), default=None)

    optimum = best(grid)
    retained = best({key: grid[key] for key in alternative})
    selected = best(alternative)

    def regret(key: str | None) -> float | None:
        if optimum is None or key is None or not grid[key]["feasible"]:
            return None
        return grid[key][metric] / grid[optimum][metric] - 1

    return {
        "best_grid_id": optimum,
        "best_grid_value": grid[optimum][metric] if optimum else None,
        "best_retained_id": retained,
        "best_retained_grid_value": grid[retained][metric] if retained else None,
        "retained_regret_fraction": regret(retained),
        "selected_id": selected,
        "selected_value": alternative[selected][metric] if selected else None,
        "selected_grid_value": grid[selected][metric] if selected else None,
        "selected_grid_feasible": grid[selected]["feasible"] if selected else None,
        "selected_regret_fraction": regret(selected),
    }


def compare(baseline: Path, alternative: Path) -> dict:
    """Score only full runs. Search costs include pilots recorded by the runner."""
    base, grid = _load(baseline)
    other, candidates = _load(alternative)
    if base["strategy"] != "grid":
        raise ValueError("The baseline must be a full grid search")
    for field in _CONDITIONS:
        if base[field] != other[field]:
            raise ValueError(f"Incompatible experiments: {field} differs")
    for key, candidate in candidates.items():
        if key not in grid:
            raise ValueError(f"Candidate {key} is missing from the grid")
        for field in ("plan", "samples", "depth"):
            if grid[key][field] != candidate[field]:
                raise ValueError(f"Candidate {key} has a different {field}")

    front = {key for key, row in grid.items() if row["pareto"]}
    retained = front.intersection(candidates)
    return {
        "comparison_key": base["comparison_key"],
        "alternative_strategy": other["strategy"],
        "grid_count": len(grid),
        "retained_count": len(candidates),
        "grid_pareto_ids": sorted(front),
        "retained_grid_pareto_ids": sorted(retained),
        "pareto_recall_fraction": len(retained) / len(front) if front else None,
        "costs": {name: _cost(base[name], other[name]) for name in _COSTS},
        "time_ms": _score(grid, candidates, "time_ms"),
        "energy_j": _score(grid, candidates, "energy_j") if base["sources"] else None,
    }
