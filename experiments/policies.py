"""Simulate bounded decisions on recorded observations. No access to held-out images."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from hiphpclib.pareto import front


@dataclass(frozen=True)
class Limit:
    rmse: float
    objective: str
    budget_key: str
    budget: float

    def __post_init__(self):
        if self.objective not in {"time_ms", "energy_j"}:
            raise ValueError("Choose time_ms or energy_j")
        if self.budget_key not in {"cost_ms", "cost_j"}:
            raise ValueError("Use milliseconds or joules")
        if not math.isfinite(self.rmse) or self.rmse < 0:
            raise ValueError("Invalid quality threshold")
        if not math.isfinite(self.budget) or self.budget <= 0:
            raise ValueError("Budget must be positive and finite")

    def best(self, rows: list[dict]) -> str | None:
        feasible = [row for row in rows if row["rmse"] <= self.rmse]
        if not feasible:
            return None
        return min(feasible, key=lambda row: (row[self.objective], row["id"]))["id"]


@dataclass(frozen=True)
class Observations:
    full: list[dict]
    pilot: list[dict]
    full_ref: dict
    pilot_ref: dict

    @classmethod
    def from_record(cls, data: dict):
        refs = data["references"]
        return cls(data["full"], data["pilot"], refs["full_ref"], refs["pilot_ref"])

    @property
    def metered(self) -> bool:
        return self.full_ref["cost_j"] is not None

    def grid_cost(self, unit: str) -> float | None:
        if unit == "cost_j" and not self.metered:
            return None
        return self.full_ref[unit] + sum(row[unit] for row in self.full)


def fronts(rows: list[dict], threshold: float) -> dict:
    allowed = [r for r in rows if r["rmse"] <= threshold]

    def ids(observations, *objectives):
        return sorted(row["id"] for row in front(observations, objectives))

    result = {
        "feasible": sorted(row["id"] for row in allowed),
        "time_error": ids(rows, "time_ms", "rmse"),
        "time_energy": None,
        "time_power_approx": None,
        "time_energy_error": None,
    }
    if rows[0]["energy_j"] is not None:
        result.update(
            time_energy=ids(allowed, "time_ms", "energy_j"),
            time_power_approx=ids(allowed, "time_ms", "power_w_approx"),
            time_energy_error=ids(rows, "time_ms", "energy_j", "rmse"),
        )
    return result


class Ledger:
    """A fixed-order replay. A censored observation never reveals its result."""

    def __init__(self, limit: Limit, metered: bool):
        self.limit = limit
        self.spent = {"cost_ms": 0.0, "cost_j": 0.0 if metered else None}
        self.seen = []
        self.censored = False

    def observe(self, row: dict) -> bool:
        if self.censored:
            raise RuntimeError("Cannot skip a timed-out observation and continue")
        key = self.limit.budget_key
        if self.spent[key] + row[key] > self.limit.budget:
            self.censored = True
            return False
        for unit in self.spent:
            if self.spent[unit] is not None:
                self.spent[unit] += row[unit]
        if "id" in row:
            self.seen.append(row)
        return True

    def report(self, policy: str, selected: str | None, checked: bool = False) -> dict:
        # The unobserved cost in the other unit cannot be reconstructed at timeout.
        charged = dict(self.spent)
        if self.censored:
            charged = {"cost_ms": None, "cost_j": None}
            charged[self.limit.budget_key] = self.limit.budget
        return {
            "policy": policy,
            "selected": selected,
            "observations": len(self.seen),
            "censored": self.censored,
            "accepted_transfer": checked,
            **charged,
        }


def decisions(
    data: Observations,
    limit: Limit,
    fixed: str,
    seed: int,
    source: Observations | None = None,
) -> list[dict]:
    """The order and the three controls are set before target measurements are revealed."""
    if not data.metered and (limit.budget_key == "cost_j" or limit.objective == "energy_j"):
        raise ValueError("Energy comparisons require measured counters")
    ids = sorted(row["id"] for row in data.full)
    if fixed not in ids:
        raise ValueError("Choose a fixed ID from the grid")
    random.Random(seed).shuffle(ids)
    if source is None:
        default = Ledger(limit, data.metered).report("fixed", fixed)
        output = [default]
        for name, reference, rows in (
            ("random-full", data.full_ref, data.full),
            ("pilot", data.pilot_ref, data.pilot),
        ):
            ledger = Ledger(limit, data.metered)
            by_id = {row["id"]: row for row in rows}
            if ledger.observe(reference):
                for key in ids:
                    if not ledger.observe(by_id[key]):
                        break
            output.append(ledger.report(name, limit.best(ledger.seen)))
        return output

    transferred = limit.best(source.full)
    raw = Ledger(limit, data.metered).report("transfer", transferred)
    ledger = Ledger(limit, data.metered)
    probes = {row["id"]: row for row in data.pilot}
    if transferred:
        ids.remove(transferred)
        ids.insert(0, transferred)
    accepted = False
    if ledger.observe(data.pilot_ref):
        for key in ids:
            if not ledger.observe(probes[key]):
                break
            if len(ledger.seen) == 3 and transferred and limit.best(ledger.seen) == transferred:
                accepted = True
                break
    return [raw, ledger.report("checked-transfer", limit.best(ledger.seen), accepted)]
