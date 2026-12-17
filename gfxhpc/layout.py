"""Map global image rows to ranks, then to the devices on each rank."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import accumulate

from .config import Device
from .images import PIXEL_BYTES
from .workers import partition


@dataclass(frozen=True)
class Layout:
    stride: int
    positions: list[list[int]]
    shards: list[list[tuple[Device, list[int]]]]
    counts: list[int]
    offsets: list[int]

    @classmethod
    def make(cls, size: int, width: int, rows: int, devices: tuple[Device, ...]) -> Layout:
        stride = width * PIXEL_BYTES
        positions = [[] for _ in range(size)]
        shards = [[] for _ in range(size)]
        groups = partition(rows, devices)
        for device, group in zip(devices, groups, strict=True):
            rank = device.rank
            if rank < 0 or rank >= size:
                raise ValueError(f"Unknown rank {rank}")
            start = len(positions[rank])
            positions[rank].extend(group)
            # Local buffers store whole device segments in plan order. Coordinates
            # within every segment remain increasing, even for sparse pilot rows.
            indices = list(range(start, start + len(group)))
            shards[rank].append((device, indices))
        counts = [len(indices) * stride for indices in positions]
        offsets = list(accumulate(counts, initial=0))[:-1]
        return cls(stride, positions, shards, counts, offsets)

    def restore(self, packed: bytearray, output: bytearray) -> None:
        if len(packed) != sum(self.counts) or len(output) != len(packed):
            raise ValueError("Incomplete MPI RGB payload")
        source = memoryview(packed)
        destination = memoryview(output)
        offset = 0
        for indices in self.positions:
            for index in indices:
                start = index * self.stride
                destination[start : start + self.stride] = source[offset : offset + self.stride]
                offset += self.stride
