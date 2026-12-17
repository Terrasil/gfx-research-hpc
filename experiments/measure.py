"""Measure sparse and full candidates, then score independently on a held-out seed."""

from __future__ import annotations

import argparse
import hashlib
import random
import sys
import time
from dataclasses import replace
from pathlib import Path
from statistics import median

from gfxhpc.config import Candidate, Experiment, checked_int, load_config
from gfxhpc.execution import Execution, Session, pool_for
from gfxhpc.experiment import reference_job
from gfxhpc.images import rmse, select_rows
from gfxhpc.records import manifest, write_csv, write_json
from gfxhpc.search import pilot_positions
from tools.audit import audit

from .catalog import BY_NAME, NAMES, PUBLIC, ROOT, select


def seeds_for(seed: int, reference_seed: int) -> dict[str, int]:
    """Rotate all streams together and prevent accidental cross-replication reuse."""
    return {
        "train": seed,
        "reference": reference_seed,
        "test": seed ^ 0x9E3779B9,
        "audit_a": reference_seed ^ 0x85EBCA6B,
        "audit_b": reference_seed ^ 0xC2B2AE35,
    }


def seed_blocks(seeds: list[int], reference: int) -> list[dict[str, int]]:
    used = set()
    blocks = []
    for seed in seeds:
        checked_int(seed, "seed", 2**32 - 1, 0)
        block = seeds_for(seed, reference ^ seeds[0] ^ seed)
        values = set(block.values())
        if len(values) != len(block) or values & used:
            raise ValueError("Repeated random stream. Change seeds or reference_seed.")
        used.update(values)
        blocks.append(block)
    return blocks


def summarize(trials: list[dict]) -> dict:
    times = [trial["batch_ms"] / trial["batch"] for trial in trials]
    energies = [trial["batch_j"] for trial in trials]
    record = {
        "time_ms": median(times),
        "mad_ms": median(abs(t - median(times)) for t in times),
        "cost_ms": sum(trial["batch_ms"] for trial in trials),
        "cost_j": None,
        "energy_j": None,
        "power_w_approx": None,
    }
    if any(value is not None for value in energies):
        if not all(value is not None and value > 0 for value in energies):
            raise ValueError("Partial or zero energy data")
        record.update(
            cost_j=sum(energies),
            energy_j=median(t["batch_j"] / t["batch"] for t in trials),
            power_w_approx=median(1000 * t["batch_j"] / t["batch_ms"] for t in trials),
        )
    return record


class Block:
    """One view, algorithm and seed. All jobs use the same persistent workers."""

    def __init__(self, config: Experiment, pool: Execution, folder: Path, seeds: dict):
        self.config = config
        self.work = config.workload
        self.pool = pool
        self.folder = folder
        self.seeds = seeds
        self.full = list(range(self.work.height))
        self.rows = pilot_positions(
            self.work.height, config.search.pilot_rows, config.search.order_seed
        )
        self.trials = []
        self.refs = {}
        self.audit_results = {}
        self.rng = random.Random(config.search.order_seed)

    def render(self, phase: str, item: Candidate, seed: int, rows: list[int], repeat: int):
        started = time.perf_counter_ns()
        self.pool.prepare(self.work, item, rows, seed)
        prepared = time.perf_counter_ns()
        batch = self.config.measurement.batch
        timing = self.pool.render(batch, measured=True)
        pixels = self.pool.image()
        elapsed = (time.perf_counter_ns() - started) / 1e6
        trial = {
            "phase": phase,
            "id": item.id,
            "round": repeat + 1,
            "seed": seed,
            "rows": len(rows),
            "batch": batch,
            "prepare_ms": (prepared - started) / 1e6,
            "elapsed_ms": elapsed,
            "batch_ms": timing.batch_ms,
            "batch_j": sum(timing.domains_j.values()) if timing.domains_j else None,
            "domains_j": timing.domains_j,
            "collect_ms": timing.collect_ms,
            "remote_bytes": timing.remote_bytes if self.pool.cluster else None,
            "worker_ms": timing.worker_ms,
            "row_counts": self.pool.row_counts,
            "sha256": hashlib.sha256(pixels).hexdigest(),
        }
        self.trials.append(trial)
        return pixels, trial

    def warmup(self):
        measure = self.config.measurement
        plans = (reference_job(self.work).plan, *self.config.plans)
        start = time.perf_counter()
        for plan in plans:
            job = Candidate("warm", min(self.work.samples), min(self.work.depths), plan)
            self.pool.prepare(self.work, job, self.full, self.seeds["train"])
            if measure.warmup:
                self.pool.render(measure.warmup)
        return time.perf_counter() - start

    def reference(self, name: str, stream: str, sparse: bool = False) -> bytes:
        item = reference_job(self.work)
        if name == "deep":
            item = replace(item, depth=min(item.depth * 2, 64))
        rows = self.rows if sparse else self.full
        image, trial = self.render(name, item, self.seeds[stream], rows, 0)
        self.refs[name] = dict(summarize([trial]), depth=item.depth, sha256=trial["sha256"])
        if not sparse:
            (self.folder / f"{name}.rgb32f").write_bytes(image)
        return image

    def score(self, key: str, image: bytes):
        path = self.folder / f"{key}.rgb32f"
        path.write_bytes(image)
        deep = self.folder / "deep.rgb32f"
        result = audit(
            path,
            self.folder / "audit_a.rgb32f",
            self.folder / "audit_b.rgb32f",
            width=self.work.width,
            height=self.work.height,
            deep=deep if deep.exists() else None,
            tile=min(32, max(1, self.work.height // 3)),
        )
        self.audit_results[key] = result
        if not self.config.measurement.save_linear:
            path.unlink()
        return result["rmse"]

    def evaluate(self, phase: str, target: bytes | None) -> list[dict]:
        sparse = phase == "pilot"
        rows = self.rows if sparse else self.full
        config = self.config
        repeats = config.search.pilot_repeats if sparse else config.measurement.repeats
        seed = self.seeds["test" if phase == "test" else "train"]
        jobs = config.candidates()
        observations = {item.id: [] for item in jobs}
        errors = {}
        for repeat in range(repeats):
            self.rng.shuffle(jobs)
            for item in jobs:
                pixels, trial = self.render(phase, item, seed, rows, repeat)
                history = observations[item.id]
                if not history:
                    if target is None:
                        errors[item.id] = self.score(item.id, pixels)
                    else:
                        errors[item.id] = rmse(pixels, target)
                elif trial["sha256"] != history[0]["sha256"]:
                    raise ValueError(f"Unstable output for {phase} {item.id}")
                history.append(trial)
        return [
            {
                "id": job.id,
                "plan": job.plan.name,
                "samples": job.samples,
                "depth": job.depth,
                "rmse": errors[job.id],
                **summarize(observations[job.id]),
            }
            for job in config.candidates()
        ]

    def run(self, name: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=False)
        settings = manifest(self.config, self.pool)
        settings.update(
            view=name,
            family=BY_NAME[name].family,
            seeds=self.seeds,
            pilot_rows=self.rows,
            driver_sha256={
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in (
                    Path(__file__),
                    ROOT / "tools/audit.py",
                    ROOT / "experiments/catalog.py",
                )
            },
            status="incomplete",
        )
        write_json(self.folder / "settings.json", settings)
        start = time.perf_counter()
        settings["initialization_s"] = self.warmup()
        sparse = self.reference("pilot_ref", "reference", sparse=True)
        result = {"pilot": self.evaluate("pilot", sparse)}
        full = self.reference("full_ref", "reference")
        if select_rows(full, self.work.width, self.rows) != sparse:
            raise ValueError("Sparse and full references disagree")
        result["full"] = self.evaluate("full", full)
        self.reference("audit_a", "audit_a")
        self.reference("audit_b", "audit_b")
        if self.work.algorithm == "path" and self.work.reference_depth < 64:
            self.reference("deep", "audit_a")
        result["test"] = self.evaluate("test", None)
        settings["acquisition_s"] = time.perf_counter() - start
        write_csv(self.folder / "trials.csv", self.trials)
        write_json(self.folder / "audit.json", self.audit_results)
        write_json(self.folder / "measurements.json", dict(result, references=self.refs))
        settings["files"] = {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in self.folder.iterdir()
            if path.name != "settings.json"
        }
        settings["status"] = "complete"
        write_json(self.folder / "settings.json", settings)


def execute(args, session: Session | None) -> None:
    config = load_config(args.profile)
    if args.require_energy and not config.measurement.sources:
        raise ValueError("Configure measurement.sources for energy research")
    names = tuple(args.views or (PUBLIC if args.public_only else NAMES))
    scenes = select(names)
    blocks = seed_blocks(args.seeds or [config.workload.seed], config.workload.reference_seed)
    if len(set(args.algorithms)) != len(args.algorithms):
        raise ValueError("Duplicate algorithm")
    args.out.mkdir(parents=True, exist_ok=False)
    write_json(
        args.out / "design.json",
        {
            "views": names,
            "algorithms": args.algorithms,
            "seeds": blocks,
            "profile_sha256": hashlib.sha256(args.profile.read_bytes()).hexdigest(),
        },
    )
    for seeds in blocks:
        seed = seeds["train"]
        order_seed = config.search.order_seed ^ seed
        jobs = [(name, algorithm) for name in names for algorithm in args.algorithms]
        random.Random(order_seed).shuffle(jobs)
        for name, algorithm in jobs:
            work = replace(
                config.workload,
                scene=scenes[name],
                algorithm=algorithm,
                seed=seed,
                reference_seed=seeds["reference"],
            )
            if algorithm == "ao":
                work = replace(work, depths=(1,), reference_depth=1)
            local = replace(
                config, workload=work, search=replace(config.search, order_seed=order_seed)
            )
            destination = args.out / str(seed) / algorithm / name
            print(f"{seed} {algorithm} {name}", flush=True)
            with pool_for(local, session) as pool:
                pool.open((reference_job(work).plan, *local.plans), local.measurement.sources)
                Block(local, pool, destination, seeds).run(name)
    print("Completed", args.out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, default=ROOT / "configs/research/smoke.toml")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--views", nargs="+", choices=NAMES)
    scope.add_argument("--public-only", action="store_true")
    parser.add_argument("--algorithms", choices=["path", "ao"], nargs="+", default=["path", "ao"])
    parser.add_argument("--seeds", type=int, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--require-energy", action="store_true")
    parser.add_argument("--mpi", action="store_true")
    args = parser.parse_args()
    if args.mpi:
        from gfxhpc.mpi import launch

        return launch(lambda session: execute(args, session))
    execute(args, None)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, RuntimeError, OSError) as exc:
        sys.exit(f"Experiment: {exc}")
