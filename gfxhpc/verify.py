"""Compare complete and sparse renders, separately from any timed experiment."""

from __future__ import annotations

import hashlib
import math
from dataclasses import replace

from .config import Candidate, Experiment
from .execution import Session, pool_for
from .experiment import reference_job
from .images import rmse, select_rows
from .search import pilot_positions


def verify(
    config: Experiment,
    references: bool = False,
    tolerance: float = 0.001,
    *,
    cpu_tolerance: float = 0.0,
    session: Session | None = None,
) -> dict:
    if any(not math.isfinite(x) or x < 0 for x in (tolerance, cpu_tolerance)):
        raise ValueError("Invalid comparison tolerance")
    work = config.workload
    cpu = reference_job(work)
    probe = replace(cpu, samples=min(work.samples), depth=max(work.depths))
    positions = pilot_positions(work.height, config.search.pilot_rows, config.search.order_seed)
    rows = list(range(work.height))
    report = {
        "scene": work.scene_name,
        "scene_key": work.scene_key,
        "algorithm": work.algorithm,
        "plans": [],
        "passed": True,
    }
    with pool_for(config, session) as pool:
        pool.open((cpu.plan, *config.plans))
        report["cluster"] = pool.cluster

        def render(item: Candidate, indices: list[int], seed: int) -> bytes | bytearray:
            pool.prepare(work, item, indices, seed)
            pool.render(1)
            return pool.image()

        target = render(probe, rows, work.seed)
        for plan in config.plans:
            item = replace(probe, plan=plan)
            full = render(item, rows, work.seed)
            partial = render(item, positions, work.seed)
            full_error = rmse(full, target)
            partial_error = rmse(partial, select_rows(target, work.width, positions))
            cpu_only = all(device.backend == "cpu" for device in plan.devices)
            limit = cpu_tolerance if cpu_only else tolerance
            ok = max(full_error, partial_error) <= limit
            report["passed"] &= ok
            report["plans"].append(
                {
                    "name": plan.name,
                    "tolerance": limit,
                    "bitwise_match": full == target,
                    "sparse_bitwise_match": partial == select_rows(target, work.width, positions),
                    "rmse_vs_cpu": full_error,
                    "sparse_rmse_vs_cpu": partial_error,
                    "sha256": hashlib.sha256(full).hexdigest(),
                    "passed": ok,
                }
            )

        if references:
            other_seed = work.reference_seed ^ 0x9E3779B9
            if other_seed == work.seed:
                other_seed ^= 1
            base = render(cpu, rows, work.reference_seed)
            alternate = render(cpu, rows, other_seed)
            report["reference_pair_rmse"] = rmse(base, alternate)
            if work.algorithm == "path" and work.reference_depth < 64:
                deep = replace(cpu, depth=min(64, 2 * cpu.depth))
                extended = render(deep, rows, work.reference_seed)
                report["deeper_reference_rmse"] = rmse(base, extended)
                report["deeper_reference_depth"] = deep.depth
    return report
