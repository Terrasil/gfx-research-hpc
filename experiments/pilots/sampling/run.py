"""Measure a fixed grid and small independent probes using the project's CPU worker."""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
import sys
from time import perf_counter_ns

import numpy as np

WIDTH, HEIGHT = 64, 36
DEPTHS = (2, 3, 6)
BUDGETS = (4, 8, 16, 32)
SEEDS = (3917, 4049, 5231, 6841, 7877, 9199)
REF_SEEDS = (1518007, 8317091)
ORDER_SEED = 38619


@dataclass(frozen=True)
class Request:
    role: str
    depth: int
    count: int
    offset: int = 0
    threads: int = 8


def requests():
    for depth in DEPTHS:
        for count in BUDGETS:
            yield Request("grid", depth, count)
        for offset in (0, 2):
            yield Request("probe", depth, 2, offset)
    for offset, count in ((0, 2), (2, 2), (4, 4), (8, 8), (16, 16)):
        yield Request("reuse", 3, count, offset)
    yield Request("threads", 3, 8, threads=4)


def render(pool, frame, plan, job, rows, seed):
    from gfxhpc.config import Candidate

    start = perf_counter_ns()
    candidate = Candidate(job.role, job.count, job.depth, plan, job.offset)
    pool.prepare(frame, candidate, rows, seed)
    pool.render(1)
    data = pool.image()
    elapsed = (perf_counter_ns() - start) / 1e6
    pixels = np.frombuffer(data, dtype="<f4").reshape(len(rows), WIDTH, 3)
    if not np.isfinite(pixels).all():
        raise ValueError("Invalid radiance")
    return pixels, elapsed


def run(project, out):
    sys.path[:0] = [str(project), str(project.parent / "hiphpclib" / "src")]
    from experiments.catalog import VIEWS, load_view
    from gfxhpc.config import Frame
    from gfxhpc.rendering import uniform_plan
    from gfxhpc.records import machine
    from gfxhpc.workers import Pool

    out.mkdir(parents=True, exist_ok=False)
    manifest = dict(width=WIDTH, height=HEIGHT, seeds=SEEDS, references=REF_SEEDS,
                    machine=machine(), numpy=np.__version__, python=platform.python_version(),
                    energy=None, status="running", scenes={})
    plans = {n: uniform_plan(1, threads=n) for n in (4, 8)}
    order = random.Random(ORDER_SEED)
    all_rows = list(range(HEIGHT))
    with Pool() as pool, (out / "times.csv").open("w", newline="") as times:
        pool.open(tuple(plans.values()))
        manifest["workers"] = pool.inventory
        writer = csv.writer(times)
        writer.writerow(["view", "family", "key", "seed", "render_seed", "role",
                         "depth", "count", "offset", "threads", "rows", "ms", "sha256"])
        for view in VIEWS:
            scene = load_view(view.name)
            frame = Frame("path", scene, WIDTH, HEIGHT)
            _, warmup = render(pool, frame, plans[8], Request("warm", 3, 2), all_rows, 3011)
            manifest["scenes"][view.name] = dict(scene=scene.sha256, mesh=scene.mesh.sha256,
                                                  family=view.family, warmup_ms=warmup)
            arrays = {}
            print(view.name, "warm", round(warmup), flush=True)
            for seed in (*REF_SEEDS, *SEEDS):
                jobs = [Request("ref", 6, 128)] if seed in REF_SEEDS else list(requests())
                order.shuffle(jobs)
                rng = random.Random(100000 + seed)
                subset = [start + rng.randrange(3) for start in range(0, HEIGHT, 3)]
                for job in jobs:
                    if job.role == "probe":
                        rows, render_seed = subset, seed + 500000
                    else:
                        rows, render_seed = all_rows, seed
                    data, ms = render(pool, frame, plans[job.threads], job, rows, render_seed)
                    key = f"img{len(arrays):04}"
                    arrays[key] = data
                    writer.writerow([view.name, view.family, key, seed, render_seed,
                                     *asdict(job).values(), " ".join(map(str, rows)), ms,
                                     sha256(data.tobytes()).hexdigest()])
                times.flush()
                print(view.name, seed, "done", len(arrays), flush=True)
            np.savez_compressed(out / (view.name + ".npz"), **arrays)
            (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    manifest["status"] = "complete"
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    run(args.project.resolve(), args.out)
