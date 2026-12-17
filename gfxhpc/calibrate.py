"""Use separate full-image measurements to propose initial static row weights."""

from __future__ import annotations

import random
from dataclasses import replace
from statistics import median

from hiphpclib.planning import weights as weights

from .config import Candidate, Experiment, Plan
from .execution import Session, pool_for
from .workers import partition


def calibrate(config: Experiment, *, session: Session | None = None) -> dict:
    work = config.workload
    rows = list(range(work.height))
    devices = {}
    for plan in config.plans:
        for device in plan.devices:
            devices[(device.key, device.tuning)] = replace(device, weight=1)

    samples = work.samples[len(work.samples) // 2]
    depth = max(work.depths)
    trials = {key: [] for key in devices}
    rng = random.Random(config.search.order_seed)
    order = list(devices)
    with pool_for(config, session) as pool:
        pool.open(config.plans)
        for _ in range(config.measurement.repeats):
            rng.shuffle(order)
            for key in order:
                device = devices[key]
                solo = Plan(device.key, (device,))
                probe = Candidate("probe", samples, depth, solo)
                pool.prepare(work, probe, rows, work.seed)
                pool.render(max(1, config.measurement.warmup))
                timing = pool.render(config.measurement.batch)
                trials[key].append(timing.batch_ms / config.measurement.batch)

    best = {}
    for key, tuning in trials:
        elapsed = median(trials[(key, tuning)])
        if key not in best or elapsed < best[key]["time_ms"]:
            device = devices[key, tuning]
            option = "threads" if device.backend == "cpu" else "block"
            best[key] = {"time_ms": elapsed, option: tuning}
    times = {key: row["time_ms"] for key, row in best.items()}
    suggested = weights(times, max(config.search.pilot_rows, len(times)))
    proposal = []
    for key, info in best.items():
        tuning = info.get("threads", info.get("block"))
        device = devices[key, tuning]
        proposal.append(replace(device, weight=suggested[key]))

    groups = partition(work.height, tuple(proposal))
    for item, group in zip(proposal, groups, strict=True):
        best[item.key]["weight"] = item.weight
        best[item.key]["rows"] = len(group)
    return {
        "scene": work.scene_name,
        "scene_key": work.scene_key,
        "cluster": pool.cluster,
        "samples": samples,
        "depth": depth,
        "standalone_medians_and_proposed_weights": best,
        "note": "Initial weights only. Measure the combined plan against the fastest single device.",
    }
