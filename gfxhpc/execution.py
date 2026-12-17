"""Shared contract for direct execution and MPI-coordinated experiments."""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Protocol

from hiphpclib.launch_guard import prevent_parallel_writers as guard

from .config import Candidate, Experiment, Frame, Plan, RenderConfig
from .workers import Pool, Timing


class Execution(Protocol):
    cluster: dict | None

    @property
    def inventory(self) -> dict: ...

    @property
    def meter_info(self) -> dict: ...

    @property
    def row_counts(self) -> dict[str, int]: ...

    def open(self, plans: tuple[Plan, ...], sources: tuple[str, ...] = ()) -> None: ...

    def prepare(self, scene: Frame, candidate: Candidate, rows: list[int], seed: int) -> None: ...

    def render(self, batch: int, measured: bool = False) -> Timing: ...

    def image(self) -> bytes | bytearray: ...


class Session(Protocol):
    size: int

    def pool(self, config: Experiment | RenderConfig) -> AbstractContextManager[Execution]: ...

    def doctor(self) -> dict: ...


def prevent_parallel_writers() -> None:
    guard("Use mpiexec -n N python -m gfxhpc.mpi for distributed runs")


def check_launch(config: Experiment | RenderConfig, session: Session | None) -> None:
    if session is None:
        prevent_parallel_writers()
    actual = session.size if session else 1
    if config.cluster.size != actual:
        raise ValueError(
            f"Expected {config.cluster.size} MPI ranks, got {actual}. "
            f"Use mpiexec -n {config.cluster.size} python -m gfxhpc.mpi"
        )


def pool_for(
    config: Experiment | RenderConfig, session: Session | None
) -> AbstractContextManager[Execution]:
    check_launch(config, session)
    return session.pool(config) if session else Pool()
