"""The local part of an MPI job. Only this process touches its own devices."""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable
from typing import TypeVar

from .config import Candidate, Frame, Plan
from .layout import Layout
from .records import fingerprint, machine, source_hashes
from .workers import Pool

T = TypeVar("T")


class Rank:
    def __init__(self, comm, mpi):
        self.comm = comm
        self.mpi = mpi
        self.index = comm.rank
        self.pool = Pool()
        self.output = bytearray()
        self.packed = bytearray()
        self.layout: Layout | None = None

    def close(self) -> None:
        self.pool.close()
        self.pool.workers.clear()
        self.pool.active.clear()
        self.layout = None
        self.output = bytearray()
        self.packed = bytearray()

    def open(self, plans: tuple[Plan, ...], sources: dict[int, list[str]]) -> dict:
        self.close()
        local = tuple(
            device for plan in plans for device in plan.devices if device.rank == self.index
        )
        self.pool.open((Plan("local", local),), tuple(sources[self.index]))
        inventory = self.pool.inventory
        return {
            "rank": self.index,
            "host": self.mpi.Get_processor_name(),
            "devices": list(inventory),
            "system": machine(),
            "workers": inventory,
            "meters": self.pool.meter_info,
            "source_hash": fingerprint(source_hashes()),
        }

    def prepare(self, work: Frame, item: Candidate, rows: list[int], seed: int) -> dict:
        layout = Layout.make(self.comm.size, work.width, len(rows), item.plan.devices)
        coordinates = [rows[i] for i in layout.positions[self.index]]
        self.pool.prepare_shards(work, item, coordinates, seed, layout.shards[self.index])
        self.layout = layout
        if self.index == 0:
            length = sum(layout.counts)
            # Avoid a signed count overflow on installations with the MPI-3 API.
            if length > 2**31 - 1 and self.mpi.Get_version()[0] < 4:
                raise ValueError("This MPI-3 installation needs a smaller image for Gatherv")
            if len(self.output) != length:
                self.packed = bytearray(length)
                self.output = bytearray(length)
        return self.pool.row_counts

    def coordinated(self, operation: Callable[[], T]) -> T:
        """All ranks agree to continue or fail before entering the next collective."""
        failure = None
        try:
            result = operation()
        except Exception as error:
            failure = f"rank {self.index}: {type(error).__name__}: {error}"
        failures = self.comm.allgather(failure)
        if any(failures):
            raise RuntimeError(" | ".join(reason for reason in failures if reason))
        return result

    def _render_local(self) -> tuple[bytes | bytearray, dict[str, float]]:
        if not self.pool.active:
            return b"", {}
        timing = self.pool.render(1)
        data = self.pool.image()
        if len(data) != self.layout.counts[self.index]:
            raise RuntimeError("Worker returned an incomplete image")
        return data, timing.worker_ms

    def _collect(self, data: bytes | bytearray) -> float:
        layout = self.layout
        destination = None
        if self.index == 0:
            destination = [self.packed, layout.counts, layout.offsets, self.mpi.BYTE]
        start = time.perf_counter_ns()
        self.comm.Gatherv([data, self.mpi.BYTE], destination, root=0)
        if self.index == 0:
            layout.restore(self.packed, self.output)
        return (time.perf_counter_ns() - start) / 1e6

    def render(self, batch: int, measured: bool) -> dict:
        # The control message is outside the measurement. Each batch iteration
        # delivers an independently assembled image to rank 0.
        if measured:
            self.coordinated(self.pool.meter.start)
        self.comm.Barrier()
        start = time.perf_counter_ns()
        native = defaultdict(float)
        collect_ms = 0.0
        for _ in range(batch):
            data, durations = self.coordinated(self._render_local)
            collect_ms += self.coordinated(lambda data=data: self._collect(data))
            for key, value in durations.items():
                native[key] += value
        self.comm.Barrier()
        elapsed = (time.perf_counter_ns() - start) / 1e6
        energy = self.pool.meter.stop() if measured else {}
        return {
            "worker_ms": dict(native),
            "domains_j": energy,
            "batch_ms": elapsed,
            "collect_ms": collect_ms,
            "remote_bytes": sum(self.layout.counts[1:]),
        }
