"""Measure strong or sample-based weak scaling with one MPI rank per node."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from pathlib import Path
from statistics import mean, median

from experiments.catalog import load_view
from gfxhpc.config import ALGORITHMS, Candidate, Cluster, Frame, RenderConfig, checked_int
from gfxhpc.execution import Session, pool_for
from gfxhpc.images import PIXEL_BYTES
from gfxhpc.mpi import launch
from gfxhpc.rendering import BACKENDS, uniform_plan
from gfxhpc.workers import Timing


def sample_count(mode: str, ranks: int, height: int, base: int) -> int:
    checked_int(ranks, "MPI ranks", height)
    if mode == "weak":
        if height % ranks:
            raise ValueError("Weak scaling needs height divisible by the number of ranks")
        base *= ranks
    elif mode != "strong":
        raise ValueError("Expected strong or weak scaling")
    return checked_int(base, "samples per pixel", 1048576)


def measure(timing: Timing, width: int, counts: dict[str, int]) -> dict:
    durations = timing.worker_ms
    if durations.keys() != counts.keys():
        raise ValueError("Missing or unexpected worker times")
    if any(not math.isfinite(ms) or ms <= 0 for ms in durations.values()):
        raise ValueError("Invalid worker time")
    rows = sum(count for key, count in counts.items() if not key.startswith("r0/"))
    if timing.remote_bytes != rows * width * PIXEL_BYTES:
        raise ValueError("Incomplete RGB transfer")
    return {
        "time_ms": timing.batch_ms,
        "collect_ms": timing.collect_ms,
        "remote_bytes": timing.remote_bytes,
        "worker_ms": durations,
        "imbalance": max(durations.values()) / mean(durations.values()) - 1,
    }


def hardware_signature(topology: dict, workers: dict) -> dict:
    """Compare equivalent resources without matching hostnames or rank identifiers."""
    signatures = []
    for node in topology["nodes"]:
        (key,) = node["devices"]
        worker = workers[key]
        system = node["system"]
        signatures.append(
            {
                "code": node["source_hash"],
                "cpu": system["cpu"],
                "machine": system["machine"],
                "python": system["python"],
                "backend_device": worker["description"].partition(" PCI ")[0],
                "binary": worker["sha256"],
            }
        )
    if any(item != signatures[0] for item in signatures):
        raise ValueError("Use identical devices and binaries across ranks for scaling")
    return signatures[0]


def run(args: argparse.Namespace, session: Session) -> None:
    if args.out.exists():
        raise FileExistsError(f"Output already exists: {args.out}")
    size = session.size
    if args.allow_local and args.backend != "cpu" and size > 1:
        raise ValueError("Use one GPU rank per host to avoid sharing a device")
    width = checked_int(args.width, "width", 16384)
    height = checked_int(args.height, "height", 16384)
    samples = sample_count(args.mode, size, height, args.samples)
    ao = args.algorithm == "ao"
    depth = args.depth if args.depth is not None else (1 if ao else 4)
    checked_int(depth, "depth", 1 if ao else 64)
    checked_int(args.seed, "seed", 2**32 - 1, 0)
    checked_int(args.repeats, "repeats", 10000)
    checked_int(args.warmup, "warmup", 100, 0)
    plan = uniform_plan(
        size, args.backend, threads=args.threads, block=args.block, index=args.index
    )
    device = plan.devices[0]
    checked_int(device.tuning, "thread or block size", 1024)
    checked_int(device.index, "device index", 1023, 0)

    frame = Frame(args.algorithm, load_view(args.view), width, height)
    job = Candidate("scaling", samples, depth, plan)
    config = RenderConfig(Cluster(size, distinct_hosts=not args.allow_local), plan)
    trials = []
    digest = None
    with pool_for(config, session) as pool:
        pool.open((plan,))
        hardware = hardware_signature(pool.cluster, pool.inventory)
        start = time.perf_counter_ns()
        pool.prepare(frame, job, list(range(height)), args.seed)
        prepare_ms = (time.perf_counter_ns() - start) / 1e6
        if args.warmup:
            pool.render(args.warmup)
        for _ in range(args.repeats):
            trials.append(measure(pool.render(1), width, pool.row_counts))
            current = hashlib.sha256(pool.image()).hexdigest()
            if digest is not None and current != digest:
                raise RuntimeError("Image bytes changed between identical trials")
            digest = current
        settings = {key: value for key, value in vars(args).items() if key != "out"}
        settings.update(
            scene_sha256=frame.scene_key,
            hardware=hardware,
            mpi=pool.cluster["mpi"],
            driver_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        )
        result = {
            "settings": settings,
            "ranks": size,
            "cluster": pool.cluster,
            "workers": pool.inventory,
            "samples_per_pixel": samples,
            "sha256_rgb32f": digest,
            "prepare_ms": prepare_ms,
            "row_counts": pool.row_counts,
            "trials": trials,
        }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2, allow_nan=False)
    print(args.out)


def summary(results: list[dict]) -> list[dict]:
    runs = sorted(results, key=lambda row: row["ranks"])
    if not runs or runs[0]["ranks"] != 1:
        raise ValueError("Include a one-rank MPI run as baseline")
    if len({row["ranks"] for row in runs}) != len(runs):
        raise ValueError("Expected one run per rank count")
    settings = runs[0]["settings"]
    mode = settings["mode"]
    rows = []
    for run_data in runs:
        if run_data["settings"] != settings:
            raise ValueError("Incompatible scene, scaling mode, hardware, software or settings")
        ranks = run_data["ranks"]
        if not settings.get("allow_local") and run_data["cluster"]["hosts"] != ranks:
            raise ValueError("Distributed scaling requires a different host per rank")
        if mode == "strong" and run_data["sha256_rgb32f"] != runs[0]["sha256_rgb32f"]:
            raise ValueError("Strong scaling requires identical image bytes")
        samples = sample_count(mode, ranks, settings["height"], settings["samples"])
        if run_data["samples_per_pixel"] != samples:
            raise ValueError("Unexpected workload size")
        trials = run_data["trials"]
        times = [trial["time_ms"] for trial in trials]
        if (
            not times
            or len(times) != settings["repeats"]
            or any(t <= 0 or not math.isfinite(t) for t in times)
        ):
            raise ValueError("Incomplete or invalid timing data")
        ms = median(times)
        baseline_ms = rows[0]["time_ms"] if rows else ms
        ratio = baseline_ms / ms
        rows.append(
            {
                "ranks": ranks,
                "hosts": run_data["cluster"]["hosts"],
                "samples_per_pixel": samples,
                "time_ms": ms,
                "mad_ms": median(abs(t - ms) for t in times),
                "speedup": ratio if mode == "strong" else None,
                "efficiency": ratio / ranks if mode == "strong" else ratio,
                "primary_samples_s": 1000 * samples * settings["width"] * settings["height"] / ms,
                "collect_ms": median(t["collect_ms"] for t in trials),
                "remote_bytes": trials[0]["remote_bytes"],
                "imbalance": median(t["imbalance"] for t in trials),
            }
        )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    start = commands.add_parser("run")
    start.add_argument("--mode", choices=["strong", "weak"], required=True)
    start.add_argument("--view", required=True)
    start.add_argument("--out", type=Path, required=True)
    start.add_argument("--allow-local", action="store_true", help="Single-host smoke tests")
    start.add_argument("--profile", default="stock", help="Label for hardware settings and binding")
    start.add_argument("--width", type=int, default=384)
    start.add_argument("--height", type=int, default=216)
    start.add_argument("--algorithm", choices=ALGORITHMS, default="path")
    start.add_argument("--samples", type=int, default=8, help="Samples per pixel at one rank")
    start.add_argument("--depth", type=int)
    start.add_argument("--seed", type=int, default=514)
    start.add_argument("--backend", choices=BACKENDS, default="cpu")
    start.add_argument("--index", type=int)
    start.add_argument("--threads", type=int)
    start.add_argument("--block", type=int)
    start.add_argument("--repeats", type=int, default=5)
    start.add_argument("--warmup", type=int, default=1)
    report = commands.add_parser("summary")
    report.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        return launch(lambda session: run(args, session))
    runs = [json.loads(path.read_bytes()) for path in args.files]
    print(json.dumps(summary(runs), indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, RuntimeError, OSError) as exc:
        sys.exit(f"Scaling: {exc}")
