"""Coordinator and rank service loop. Native workers never access network sockets."""

from __future__ import annotations

from contextlib import ExitStack

from hiphpclib.mpi import MpiSession as BaseSession

from .config import Candidate, Experiment, Frame, Plan, RenderConfig, sources_by_rank
from .diagnostics import doctor
from .rank import Rank
from .workers import Timing


def qualified(nodes: list[dict], field: str) -> dict:
    """Retain the MPI rank on counters, even when two hosts use equal sysfs paths."""
    return {
        f"r{rank}/{key}" if len(nodes) > 1 else key: value
        for rank, node in enumerate(nodes)
        for key, value in node[field].items()
    }


class ClusterPool(ExitStack):
    def __init__(self, session: MpiSession, config: Experiment | RenderConfig):
        super().__init__()
        self.session = session
        self.config = config
        self.cluster = None
        self.row_counts = {}
        self.inventory = {}
        self.meter_info = {}
        self._rendered = False

    def open(self, plans: tuple[Plan, ...], sources: tuple[str, ...] = ()) -> None:
        self.session.check_hosts(self.config, bool(sources))
        if sources and not isinstance(self.config, Experiment):
            raise ValueError("Energy measurement requires an experiment")
        meters = (
            sources_by_rank(self.config)
            if sources
            else {index: [] for index in range(self.session.size)}
        )
        self.callback(self.session.request, "close")
        nodes = self.session.request("open", plans, meters)
        if len({node["source_hash"] for node in nodes}) != 1:
            raise RuntimeError("Different source trees on MPI ranks. Deploy the same release.")
        self.meter_info = qualified(nodes, "meters")
        if set(self.meter_info) != set(sources):
            raise RuntimeError("MPI meter inventory differs from the configuration")
        for node in nodes:
            self.inventory.update(node.pop("workers"))
            node.pop("meters")
        self.cluster = self.session.topology(nodes)

    def prepare(self, scene: Frame, candidate: Candidate, rows: list[int], seed: int) -> None:
        self._rendered = False
        counts = self.session.request("prepare", scene, candidate, rows, seed)
        self.row_counts = {key: count for subset in counts for key, count in subset.items()}
        expected = {device.key for device in candidate.plan.devices}
        if set(self.row_counts) != expected or sum(self.row_counts.values()) != len(rows):
            raise RuntimeError("Incomplete row distribution")

    def render(self, batch: int, measured: bool = False) -> Timing:
        nodes = self.session.request("render", batch, measured)
        root = nodes[0]
        self._rendered = True
        durations = {key: ms for node in nodes for key, ms in node["worker_ms"].items()}
        energy = qualified(nodes, "domains_j")
        if measured and set(energy) != set(self.meter_info):
            raise RuntimeError("Incomplete MPI energy measurement")
        return Timing(root["batch_ms"], durations, energy, root["collect_ms"], root["remote_bytes"])

    def image(self) -> bytes:
        if not self._rendered:
            raise RuntimeError("Render before requesting the assembled image")
        # A caller may retain the reference while the next run reuses the buffer.
        return bytes(self.session.local.output)


class MpiSession(BaseSession):
    """Attach the graphics experiment protocol to the generic MPI dispatcher."""

    def __init__(self, comm, mpi):
        super().__init__(comm, mpi)
        self.local = Rank(comm, mpi)
        self.register("doctor", self._diagnostics)
        self.register("open", self.local.open)
        self.register("prepare", self.local.prepare)
        self.register("render", self.local.render)
        self.register("close", self.local.close)

    def close(self) -> None:
        self.local.close()

    def _diagnostics(self) -> dict:
        return {"rank": self.comm.rank, "host": self.hosts[self.comm.rank], **doctor()}

    def check_hosts(self, config: Experiment | RenderConfig, metered: bool) -> None:
        if len(set(self.hosts)) == self.size:
            return
        if config.cluster.distinct_hosts:
            raise ValueError("distinct_hosts requires a different host for each MPI rank")
        if metered:
            raise ValueError("Use one MPI rank per host to avoid duplicate energy counters")

    def pool(self, config: Experiment | RenderConfig) -> ClusterPool:
        return ClusterPool(self, config)

    def doctor(self) -> dict:
        return self.topology(self.request("doctor"))
