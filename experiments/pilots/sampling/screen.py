"""Exploratory: can the first four samples rule out a futile sweep?"""
import argparse
import csv
from pathlib import Path
from statistics import median

import numpy as np

from .spatial import write_csv
from .run import SEEDS, REF_SEEDS
from .analyze import LIMITS


def read(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def evaluate(data, results):
    times = read(data / "times.csv")
    grid = read(results / "grid.csv")
    decisions = read(results / "pairs.csv")
    views = list(dict.fromkeys(r["view"] for r in times))
    for view in views:
        with np.load(data / f"{view}.npz", allow_pickle=False) as files:
            frame = {(int(r["seed"]), r["role"], int(r["depth"]), int(r["count"])):
                     files[r["key"]].astype(float) for r in times
                     if r["view"] == view and r["role"] in ("grid", "ref")}
        a, b = [frame[s, "ref", 6, 128] for s in REF_SEEDS]
        for seed in SEEDS:
            case = [r for r in grid if r["view"] == view and int(r["seed"]) == seed]
            spent = [float(r["ms"]) for r in times if r["view"] == view and
                     int(r["seed"]) == seed and r["role"] == "reuse" and int(r["offset"]) < 4]
            assert len(spent) == 2 and len(case) == 12
            image = frame[seed, "grid", 3, 8]
            error = np.square(image - (a+b)/2).mean(axis=-1)
            k = int(np.ceil(error.size * .01))
            share = np.sort(error.ravel())[-k:].sum() / error.sum()
            for limit in LIMITS:
                policy = next(r for r in decisions if r["view"] == view and
                              int(r["seed"]) == seed and r["method"] == "reuse" and
                              float(r["limit"]) == limit)
                reject = float(policy["predicted"]) > limit
                if reject:
                    assert int(policy["spp"]) == 32
                feasible = any(float(r["rmse"]) <= limit for r in case)
                yield dict(limit=limit, view=view, seed=seed, reject=int(reject),
                           feasible=int(feasible), false_rejection=int(reject and feasible),
                           missed_futile=int(not feasible and not reject),
                           share_top1pct=share, grid_ms=sum(float(r["ms"]) for r in case),
                           probe_ms=sum(spent) + float(policy["extra_ms"]),
                           reuse_ms=float(policy["total_ms"]),
                           actual_pass=int(policy["passed"]))


def aggregate(rows):
    for limit in LIMITS:
        cases = [r for r in rows if r["limit"] == limit]
        rejects = [r for r in cases if r["reject"]]
        full = sum(r["grid_ms"] for r in cases)
        screened = sum(r["probe_ms"] for r in cases) + sum(
            r["grid_ms"] for r in cases if not r["reject"])
        old = sum(r["reuse_ms"] for r in cases)
        new = sum(r["probe_ms"] if r["reject"] else r["reuse_ms"] for r in cases)
        yield dict(limit=limit, reject=len(rejects), infeasible=sum(not r["feasible"] for r in cases),
                   lost_feasible=sum(r["false_rejection"] for r in cases),
                   missed_futile=sum(r["missed_futile"] for r in cases),
                   grid_ms=full, screened_grid_ms=screened, saving_pct=100 * (1-screened/full),
                   reuse_ms=old, early_stop_ms=new, reuse_saving_pct=100 * (1-new/old),
                   lost_successful_outputs=sum(r["actual_pass"] for r in rejects))


def report(data, results):
    rows = list(evaluate(data, results))
    write_csv(results / "screen.csv", rows)
    write_csv(results / "screen_summary.csv", list(aggregate(rows)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    report(args.data, args.results)
