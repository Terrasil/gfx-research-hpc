"""Measure one decision and its output, including reference, setup and optional idle time."""

from __future__ import annotations

import argparse
import hashlib
import math
import sys
import time
from dataclasses import replace
from pathlib import Path

from gfxhpc.energy import create_meter
from hiphpclib.mpi import launch

from gfxhpc.cluster import MpiSession
from gfxhpc.config import Experiment, load_config, sources_by_rank
from gfxhpc.execution import check_launch, pool_for
from gfxhpc.experiment import reference_job
from gfxhpc.records import manifest, write_csv, write_json

from .catalog import NAMES, ROOT, load_view
from .measure import Block, seed_blocks


class Window:
    """One independent meter per physical host for the complete application window."""

    def __init__(self):
        self.meter = None

    def begin(self, sources):
        self.meter = create_meter(sources)
        self.started = time.perf_counter_ns()
        self.meter.start()

    def end(self) -> dict:
        domains = self.meter.stop()
        seconds = (time.perf_counter_ns() - self.started) / 1e9
        return {"seconds": seconds, "domains_j": domains}


class WindowSession(MpiSession):
    def __init__(self, comm, mpi):
        super().__init__(comm, mpi)
        self.window = Window()
        self.register("begin_window", lambda groups: self.window.begin(groups[comm.rank]))
        self.register("end_window", self.window.end)


def totals(windows: list[dict]) -> dict:
    energies = [sum(w["domains_j"].values()) for w in windows]
    if not any(w["domains_j"] for w in windows):
        return {"energy_j": None, "sum_mean_power_w": None}
    if not all(e > 0 and math.isfinite(e) for e in energies):
        raise ValueError("Incomplete energy window")
    return {
        "energy_j": sum(energies),
        "sum_mean_power_w": sum(e / w["seconds"] for w, e in zip(windows, energies, strict=True)),
    }


def choose(block: Block, args):
    jobs = {item.id: item for item in block.config.candidates()}
    if args.policy == "fixed":
        return jobs[args.fixed], []
    sparse = args.policy == "pilot"
    key = "pilot" if sparse else "full"
    target = block.reference(f"{key}_ref", "reference", sparse=sparse)
    results = block.evaluate(key, target)
    feasible = [row for row in results if row["rmse"] <= args.max_rmse]
    if not feasible:
        return None, results
    best = min(feasible, key=lambda row: (row[args.objective], row["id"]))
    return jobs[best["id"]], results


def run_window(config: Experiment, args, session: WindowSession | None) -> int:
    check_launch(config, session)
    sources = config.measurement.sources
    if not sources and (args.require_energy or args.objective == "energy_j"):
        raise ValueError("Choose measurement.sources before an energy experiment")
    if args.policy == "fixed" and args.fixed not in {job.id for job in config.candidates()}:
        raise ValueError("Use --fixed with an existing candidate ID")
    seeds = seed_blocks([config.workload.seed], config.workload.reference_seed)[0]
    window = Window()
    if session:
        session.check_hosts(config, bool(sources))
    args.out.mkdir(exist_ok=False, parents=True)
    write_json(args.out / "window.json", {"status": "incomplete"})
    if session:
        session.request("begin_window", sources_by_rank(config))
    else:
        window.begin(list(sources))
    started = time.perf_counter()
    try:
        with pool_for(config, session) as pool:
            if args.policy == "fixed":
                plans = tuple(c.plan for c in config.candidates() if c.id == args.fixed)
            else:
                plans = (reference_job(config.workload).plan, *config.plans)
            pool.open(plans, sources)
            block = Block(config, pool, args.out, seeds)
            if args.policy != "fixed":
                block.warmup()
            job, rows = choose(block, args)
            selection_s = time.perf_counter() - started
            if job:
                image, trial = block.render("output", job, seeds["test"], block.full, 0)
                (args.out / "output.rgb32f").write_bytes(image)
            completed_s = time.perf_counter() - started
            meta = manifest(config, pool)
        if args.deadline_s is not None:
            remaining = args.deadline_s - (time.perf_counter() - started)
            if remaining > 0:
                time.sleep(remaining)
    finally:
        windows = session.request("end_window") if session else [window.end()]
    report = {
        "status": "rendered" if job else "no_selection",
        "policy": args.policy,
        "algorithm": args.algorithm,
        "view": args.view,
        "objective": args.objective,
        "max_rmse": args.max_rmse,
        "selected": job.id if job else None,
        "output_sha256": trial["sha256"] if job else None,
        "selection_and_setup_s": selection_s,
        "completion_s": completed_s if job else None,
        "deadline_s": args.deadline_s,
        "met_deadline": bool(job) and completed_s <= args.deadline_s if args.deadline_s else None,
        "windows": windows,
        "seeds": seeds,
        "driver_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        **totals(windows),
    }
    write_json(args.out / "settings.json", meta)
    if rows:
        write_csv(args.out / "candidates.csv", rows)
    if block.trials:
        write_csv(args.out / "trials.csv", block.trials)
    write_json(args.out / "window.json", report)
    print(report["status"], report["selected"], args.out)
    return 0 if job else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--view", required=True, choices=NAMES)
    parser.add_argument("--profile", type=Path, default=ROOT / "configs/research/smoke.toml")
    parser.add_argument("--algorithm", choices=("path", "ao"), default="path")
    parser.add_argument("--policy", choices=("fixed", "pilot", "grid"), required=True)
    parser.add_argument("--fixed")
    parser.add_argument("--max-rmse", type=float, required=True)
    parser.add_argument("--objective", choices=("time_ms", "energy_j"), default="time_ms")
    parser.add_argument("--require-energy", action="store_true")
    parser.add_argument("--deadline-s", type=float)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mpi", action="store_true")
    args = parser.parse_args()
    if not math.isfinite(args.max_rmse) or args.max_rmse < 0:
        parser.error("Expected a finite nonnegative RMSE")
    if args.deadline_s is not None and (not math.isfinite(args.deadline_s) or args.deadline_s <= 0):
        parser.error("Expected a finite positive deadline")
    if (args.fixed is not None) != (args.policy == "fixed"):
        parser.error("Only fixed runs require --fixed ID")

    def coordinator(session):
        config = load_config(args.profile)
        if config.measurement.batch != 1:
            raise ValueError("Single-image windows require measurement.batch = 1")
        work = replace(config.workload, scene=load_view(args.view), algorithm=args.algorithm)
        if args.algorithm == "ao":
            work = replace(work, depths=(1,), reference_depth=1)
        options = replace(config.search, order_seed=config.search.order_seed ^ work.seed)
        return run_window(replace(config, workload=work, search=options), args, session)

    if args.mpi:
        return launch(coordinator, session_type=WindowSession)
    return coordinator(None)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, RuntimeError, OSError) as exc:
        sys.exit(f"Live: {exc}")
