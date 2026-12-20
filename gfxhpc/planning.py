"""Portable descriptions of compute resources and a weighted static partitioner."""

import math
from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True)
class Device:
    backend: str
    index: int
    tuning: int
    weight: int
    rank: int = 0

    @property
    def key(self) -> str:
        return f"r{self.rank}/{self.backend}:{self.index}"


@dataclass(frozen=True)
class Plan:
    name: str
    devices: tuple[Device, ...]


def partition(count: int, devices: tuple[Device, ...]) -> list[list[int]]:
    """Smooth weighted round robin over positions in the requested input sequence."""
    if any(type(d.weight) is not int or d.weight < 1 for d in devices):
        raise ValueError("Device weights must be positive integers")
    if type(count) is not int or count < len(devices) or not devices:
        raise ValueError("Too few elements for the device plan")
    total = sum(device.weight for device in devices)
    credits = [0] * len(devices)
    groups = [[] for _ in devices]
    for row in range(count):
        for index, device in enumerate(devices):
            credits[index] += device.weight
        winner = max(range(len(devices)), key=credits.__getitem__)
        groups[winner].append(row)
        credits[winner] -= total
    if any(not group for group in groups):
        raise ValueError("A device would be idle. Increase the element count or adjust weights.")
    return groups


def weights(times: dict[str, float], budget: int) -> dict[str, int]:
    """Apportion an integer budget, reserving at least one item per device."""
    if type(budget) is not int or budget < len(times) or not times:
        raise ValueError("Reserve at least one unit per device")
    if any(not math.isfinite(value) or value <= 0 for value in times.values()):
        raise ValueError("Invalid throughput calibration")
    rates = {key: Fraction(1) / Fraction(time) for key, time in times.items()}
    total = sum(rates.values())
    quotas = {key: budget * rate / total for key, rate in rates.items()}
    allocation = {key: max(1, int(quota)) for key, quota in quotas.items()}
    while sum(allocation.values()) > budget:
        eligible = [key for key, count in allocation.items() if count > 1]
        over = max(eligible, key=lambda key: allocation[key] - quotas[key])
        allocation[over] -= 1
    while sum(allocation.values()) < budget:
        under = max(allocation, key=lambda key: quotas[key] - allocation[key])
        allocation[under] += 1
    return allocation
