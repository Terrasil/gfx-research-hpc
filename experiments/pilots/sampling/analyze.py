"""Audit policy replay against test references only after making the decisions."""
from __future__ import annotations

import argparse
import csv
from hashlib import sha256
import json
from math import sqrt
from pathlib import Path
from statistics import mean, median

import numpy as np

from .policies import Sample, calibrate, choose, mse, same_camera
from .run import DEPTHS, BUDGETS, SEEDS, REF_SEEDS, HEIGHT, WIDTH, requests
from .spatial import write_csv


LIMITS = (0.14, 0.112, 0.168)


def load_measurements(data, view, rows):
    samples = {}
    with np.load(data / f"{view}.npz", allow_pickle=False) as archive:
        for record in rows:
            if record["view"] != view:
                continue
            image = archive[record["key"]]
            assert sha256(image.tobytes()).hexdigest() == record["sha256"]
            assert np.isfinite(image).all()
            seed = int(record["seed"])
            role = record["role"]
            assert int(record["render_seed"]) == seed + (500000 if role == "probe" else 0)
            assert image.shape == (12 if role == "probe" else HEIGHT, WIDTH, 3)
            key = (seed, role, int(record["depth"]), int(record["count"]),
                   int(record["offset"]))
            assert key not in samples and float(record["ms"]) > 0
            samples[key] = Sample(image.astype("float64"), float(record["ms"]))
    assert len(samples) == len(SEEDS) * len(list(requests())) + 2
    return samples


def recover(samples, seed):
    grid = {(d, n): samples[seed, "grid", d, n, 0] for d in DEPTHS for n in BUDGETS}
    probes = {(d, j): samples[seed, "probe", d, 2, j] for d in DEPTHS for j in (0, 2)}
    parts = {j: samples[seed, "reuse", 3, max(2, j), j] for j in (0, 2, 4, 8, 16)}
    four = samples[seed, "threads", 3, 8, 0]
    assert np.array_equal(four.image, grid[3, 8].image)
    merged = parts[0].image
    for n in BUDGETS:
        merged = (merged + parts[n // 2].image) / 2
        np.testing.assert_allclose(merged, grid[3, n].image, rtol=2e-6, atol=1e-7)
    return grid, probes, parts, four.ms


def assess(meta, samples, history):
    view = meta["view"]
    factor, training_ms, training_count = calibrate(history, view)
    a, b = [samples[k, "ref", 6, 128, 0].image for k in REF_SEEDS]
    ref = (a + b) / 2
    noise = sqrt(mse(a, b)) * .5
    for seed in SEEDS:
        grid, probes, parts, four_ms = recover(samples, seed)
        base = dict(**meta, seed=seed)
        for limit in LIMITS:
            same, same_ms = same_camera(history[view], limit)
            choices = list(choose(probes, parts, limit, factor, same))
            for method, decision, image in choices:
                d, n = decision.depth, decision.count
                direct = grid[d, n]
                compute = decision.compute_ms if image is not None else direct.ms
                if image is None:
                    image = direct.image
                error = sqrt(mse(image, ref))
                pred = decision.predicted
                historical_cost = {"transfer": training_ms, "same-camera": same_ms}
                yield "pairs", dict(**base, limit=limit, method=method, depth=d, spp=n,
                                    total_ms=compute + decision.overhead_ms,
                                    render_ms=compute, extra_ms=decision.overhead_ms,
                                    history_ms=historical_cost.get(method, 0.),
                                    rmse=error, passed=int(error <= limit),
                                    predicted=pred, factor=decision.factor,
                                    false_accept=None if pred is None else int(pred <= limit < error),
                                    ref_a=sqrt(mse(image, a)), ref_b=sqrt(mse(image, b)))
        for (d, n), measured in grid.items():
            error = sqrt(mse(measured.image, ref))
            yield "grid", dict(**base, depth=d, spp=n, ms=measured.ms, rmse=error,
                               passed=int(error <= .14), reference_noise=noise)
        yield "cpu", dict(**base, four_ms=four_ms, eight_ms=grid[3, 8].ms,
                          speedup=four_ms / grid[3, 8].ms, identical=True)
    yield "audit", dict(**meta, ref_noise=noise, history_factor=factor,
                        history_n=training_count, history_ms=training_ms, same_ms=same_ms)


def summary(rows):
    for limit in LIMITS:
        for method in dict.fromkeys(r["method"] for r in rows):
            cases = [r for r in rows if r["method"] == method and r["limit"] == limit]
            passed = sum(r["passed"] for r in cases)
            false = [r["false_accept"] for r in cases if r["false_accept"] is not None]
            yield dict(limit=limit, method=method, cases=len(cases), passed=passed,
                       false_accept=sum(false) if false else None,
                       avg_ms=mean(r["total_ms"] for r in cases),
                       median_ms=median(r["total_ms"] for r in cases),
                       avg_rmse=mean(r["rmse"] for r in cases),
                       avg_spp=mean(r["spp"] for r in cases),
                       ref_a_pass=sum(r["ref_a"] <= limit for r in cases),
                       ref_b_pass=sum(r["ref_b"] <= limit for r in cases))


def oracle(grid):
    """Diagnostic lower bounds. No solution is reported for infeasible cases."""
    for limit in LIMITS:
        for view in dict.fromkeys(r["view"] for r in grid):
            for seed in SEEDS:
                good = [r for r in grid if r["view"] == view and r["seed"] == seed
                        and r["rmse"] <= limit]
                fixed = [r for r in good if r["depth"] == 3]
                best = min(good, key=lambda x: x["ms"]) if good else None
                baseline = min((r["ms"] for r in fixed), default=None)
                yield dict(limit=limit, view=view, seed=seed, d3_ms=baseline,
                           joint_ms=best["ms"] if good else None,
                           best_depth=best["depth"] if good else None,
                           best_spp=best["spp"] if good else None)


def analyze(data, history_file, out, *, partial=False):
    history = json.loads(history_file.read_text())
    manifest = json.loads((data / "manifest.json").read_text())
    if not partial:
        assert manifest["status"] == "complete" and len(manifest["scenes"]) == 6
    assert tuple(manifest["seeds"]) == SEEDS and tuple(manifest["references"]) == REF_SEEDS
    with (data / "times.csv").open(newline="") as stream:
        raw = list(csv.DictReader(stream))
    results = {name: [] for name in ("pairs", "grid", "audit", "cpu")}
    for view, meta in manifest["scenes"].items():
        assert history[view]["scene"] == meta["scene"]
        assert history[view]["family"] == meta["family"]
        samples = load_measurements(data, view, raw)
        for name, row in assess(dict(view=view, family=meta["family"]), samples, history):
            results[name].append(row)
    results["summary"] = list(summary(results["pairs"]))
    results["oracle"] = list(oracle(results["grid"]))
    out.mkdir(exist_ok=True, parents=True)
    for name, rows in results.items():
        write_csv(out / f"{name}.csv", rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("history", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    analyze(args.data, args.history, args.output)
