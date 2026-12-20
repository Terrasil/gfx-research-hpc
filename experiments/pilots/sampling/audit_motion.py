"""Audit the rotated views. Timings and images are both measured, not modeled."""
from __future__ import annotations

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
from statistics import median, mean

import numpy as np

from .motion import METHODS, REFERENCES, TEST_SEEDS, HEIGHT, WIDTH
from .spatial import write_csv, rmse


def evaluate(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["status"] == "complete"
    with (folder / "times.csv").open(newline="") as stream:
        raw = list(csv.DictReader(stream))
    assert len(raw) == len(METHODS) * len(TEST_SEEDS) * 6
    lookup = {(r["view"], int(r["seed"]), r["method"]): r for r in raw}
    assert len(lookup) == len(raw)
    for view, meta in manifest["scenes"].items():
        assert meta["check"]
        with np.load(folder / f"{view}.npz", allow_pickle=False) as archive:
            a, b = [archive[f"ref_{s}"].astype(float) for s in REFERENCES]
            noise = rmse(a, b) / 2
            reference = (a + b) / 2
            for seed in TEST_SEEDS:
                base = archive[f"{seed}_uniform"].astype(float)
                target = rmse(base, reference)
                log_target = rmse(np.log1p(base), np.log1p(reference))
                base_ms = float(lookup[view, seed, "uniform"]["ms"])
                for method in METHODS:
                    row = lookup[view, seed, method]
                    key = f"{seed}_{method}"
                    image, counts = archive[key], archive[key + "_map"]
                    assert sha256(image.tobytes()).hexdigest() == row["sha256"]
                    assert np.isfinite(image).all() and (image >= 0).all()
                    assert int(counts.sum()) == 8 * WIDTH * HEIGHT
                    assert image.shape == (HEIGHT, WIDTH, 3)
                    plain = method.split("-")[0]
                    if plain == "uniform" or (plain == "selective" and (counts == 8).all()):
                        assert (counts == 8).all()
                    else:
                        assert [(counts == n).sum() for n in (4, 8, 16)] == [1152, 576, 576]
                    if plain == "selective":
                        control = "uniform" if (counts == 8).all() else "online"
                        expected = archive[f"{seed}_{control}"]
                        np.testing.assert_allclose(image, expected, rtol=2e-6, atol=1e-7)
                        assert np.array_equal(counts, archive[f"{seed}_{control}_map"])
                    assert row["sha256"] == lookup[view, seed, plain]["sha256"]
                    assert np.array_equal(counts, archive[f"{seed}_{plain}_map"])
                    image = image.astype(float)
                    ms = float(row["ms"])
                    error = rmse(image, reference)
                    log_error = rmse(np.log1p(image), np.log1p(reference))
                    squared = np.square(image - reference).mean(axis=-1)
                    top = int(np.ceil(squared.size * .01))
                    concentration = np.sort(squared.ravel())[-top:].sum() / squared.sum()
                    dynamic_ms = float(lookup[view, seed, plain]["ms"])
                    yield dict(view=view, seed=seed, method=method, ms=ms,
                               time_change_pct=100 * (ms / base_ms - 1),
                               dynamic_saving_pct=100 * (1 - dynamic_ms / ms),
                               variable=int(not (counts == 8).all()), ref_noise=noise, rmse=error, passed=int(error <= .14),
                               gain_pct=100 * (1 - error / target),
                               log_gain_pct=100 * (1 - log_error / log_target),
                               top1pct_error_share=concentration,
                               a_gain=rmse(base, a) - rmse(image, a),
                               b_gain=rmse(base, b) - rmse(image, b),
                               overlap=meta["overlap"])


def summarize(pairs):
    views = list(dict.fromkeys(r["view"] for r in pairs))
    for view in [*views, "ALL"]:
        for method in METHODS:
            rows = [r for r in pairs if r["method"] == method and view in (r["view"], "ALL")]
            yield dict(view=view, method=method, cases=len(rows),
                       passed=sum(r["passed"] for r in rows),
                       wins=sum(r["gain_pct"] > 0.0001 for r in rows),
                       wins_a=sum(r["a_gain"] > 1e-7 for r in rows),
                       wins_b=sum(r["b_gain"] > 1e-7 for r in rows),
                       median_gain_pct=median(r["gain_pct"] for r in rows),
                       median_log_gain_pct=median(r["log_gain_pct"] for r in rows),
                       mean_rmse=mean(r["rmse"] for r in rows),
                       mean_ms=mean(r["ms"] for r in rows),
                       median_time_change_pct=median(r["time_change_pct"] for r in rows),
                       dynamic_wins=sum(r["dynamic_saving_pct"] > 0 for r in rows),
                       median_dynamic_saving_pct=median(r["dynamic_saving_pct"] for r in rows),
                       median_top_error_pct=100*median(r["top1pct_error_share"] for r in rows))


def audit(data, out):
    out.mkdir(exist_ok=True, parents=True)
    pairs = list(evaluate(data))
    write_csv(out / "motion.csv", pairs)
    write_csv(out / "motion_summary.csv", list(summarize(pairs)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rotation", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    audit(args.rotation, args.out)
