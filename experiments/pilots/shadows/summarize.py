"""Summarize raw.csv using seeds as independent, paired sampling units."""

import argparse
import csv
from pathlib import Path

import numpy as np

SCENES = ("panel", "bars")
METHODS = (
    "local64",
    "full64",
    "full16",
    "full36",
    "full49",
    "uniform",
    "edge",
    "pilot",
    "proxy",
    "bounds36",
    "bounds64",
    "localBounds64",
)
PAIRS = [
    (a, b)
    for a in ("edge", "pilot", "uniform")
    for b in ("full16", "full36", "full49", "full64")
]
PAIRS += [("edge", "uniform"), ("pilot", "uniform"), ("edge", "pilot")]
PAIRS += [
    ("bounds64", "full64"),
    ("bounds36", "full36"),
    ("bounds64", "localBounds64"),
    ("localBounds64", "local64"),
    ("pilot", "bounds36"),
    ("pilot", "bounds64"),
]
FIELDS = [
    "spp",
    "requests",
    "messages",
    "bytes",
    "ms",
    "mse",
    "bias",
    "delta_mse",
    "delta_bias",
    "min",
    "max",
]
RESAMPLES, RNG_SEED = 20_000, 20261219


def load(path):
    records, seeds = {}, set()
    with path.open(encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src)
        if not {"scene", "method", "seed", *FIELDS}.issubset(reader.fieldnames or ()):
            raise ValueError(f"{path}: missing required columns")
        for r in reader:
            scene, method, seed = r["scene"], r["method"], int(r["seed"])
            key = scene, method, seed
            if scene not in SCENES or method not in METHODS or key in records:
                raise ValueError(f"Unknown scene/method or duplicate row: {key}")
            v = {field: float(r[field]) for field in FIELDS}
            if not np.isfinite(list(v.values())).all():
                raise ValueError(f"Nonfinite measurement: {key}")
            if any(
                v[k] < 0 for k in ("requests", "messages", "bytes", "mse", "delta_mse")
            ):
                raise ValueError(f"Negative count or squared error: {key}")
            if v["ms"] <= 0 or v["spp"] <= 0 or v["min"] > v["max"]:
                raise ValueError(f"Invalid timing, sample count or range: {key}")
            seeds.add(seed)
            records[key] = v

    seeds = sorted(seeds)
    if len(seeds) < 2:
        raise ValueError("At least two independent seeds are required")
    data = {}
    for scene in SCENES:
        data[scene] = {}
        for method in METHODS:
            missing = [s for s in seeds if (scene, method, s) not in records]
            if missing:
                raise ValueError(f"{scene}/{method}: missing seeds {missing}")
            rows = [records[scene, method, s] for s in seeds]
            cols = {k: np.array([r[k] for r in rows]) for k in FIELDS}
            if np.ptp(cols["spp"]) != 0:
                raise ValueError(f"Inconsistent spp for {scene}/{method}")
            data[scene][method] = cols

        # Only image statistics must match. Transport costs can differ.
        loc, full = data[scene]["local64"], data[scene]["full64"]
        for k in ("mse", "bias", "min", "max", "spp", "delta_mse", "delta_bias"):
            if not np.array_equal(loc[k], full[k]):
                raise ValueError(f"{scene}: local64 and full64 differ in {k}")
        if np.any(full["delta_mse"] != 0) or np.any(full["delta_bias"] != 0):
            raise ValueError(f"{scene}: nonzero full64 self-difference")
    return data, len(seeds)


def interval(name, point, samples):
    # A blank cell denotes an undefined ratio or interval. Never silently
    # discard resamples with a zero denominator.
    valid = np.isfinite(samples).all()
    lo, hi = np.quantile(samples, (0.025, 0.975)) if valid else ("", "")
    return {
        name: point if np.isfinite(point) else "",
        name + "_lo95": lo,
        name + "_hi95": hi,
    }


def rmse_ratio(a, b):
    # Pooled RMSE ratio. Each seed has the same number of evaluated pixels.
    return np.sqrt(np.divide(a, b, out=np.full(np.shape(a), np.nan), where=b > 0))


def summarize(data, n):
    summary, paired = [], []
    # The same bootstrap draws are used across all methods and both scenes.
    # This preserves pairing within each seed, including timings.
    draws = np.random.default_rng(RNG_SEED).integers(n, size=(RESAMPLES, n))
    for scene, methods in data.items():
        boot_mse = {}
        for method, v in methods.items():
            row = {
                "scene": scene,
                "method": method,
                "seeds": n,
                "spp": int(v["spp"][0]),
            }
            boot_mse[method] = v["mse"][draws].mean(axis=1)
            row.update(
                interval(
                    "pooled_rmse", np.sqrt(v["mse"].mean()), np.sqrt(boot_mse[method])
                )
            )
            row["pooled_delta_rmse"] = np.sqrt(v["delta_mse"].mean())
            row["ms_q1"], row["ms_median"], row["ms_q3"] = np.quantile(
                v["ms"], [0.25, 0.50, 0.75]
            )
            for k in ("requests", "messages", "bytes"):
                row["mean_" + k] = v[k].mean()
            for k in ("bias", "delta_bias"):
                row.update(interval("mean_" + k, v[k].mean(), v[k][draws].mean(axis=1)))
            row["min"], row["max"] = v["min"].min(), v["max"].max()
            summary.append(row)

        for a, b in PAIRS:
            va, vb = methods[a], methods[b]
            row = {"scene": scene, "A": a, "B": b, "seeds": n}
            # Smaller RMSE ratio and larger speedup favor A.
            row.update(
                interval(
                    "rmse_A_over_B",
                    rmse_ratio(va["mse"].mean(), vb["mse"].mean()),
                    rmse_ratio(boot_mse[a], boot_mse[b]),
                )
            )
            speedup = vb["ms"] / va["ms"]
            row.update(
                interval(
                    "speedup_A_vs_B",
                    np.median(speedup),
                    np.median(speedup[draws], axis=1),
                )
            )
            paired.append(row)
    return summary, paired


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=Path("results"))
    folder = parser.parse_args().directory
    data, n = load(folder / "raw.csv")
    summary, paired = summarize(data, n)
    for name, rows in (("summary.csv", summary), ("paired.csv", paired)):
        with (folder / name).open("w", newline="", encoding="utf-8") as dst:
            writer = csv.DictWriter(dst, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    print(f"{n} paired seeds, {RESAMPLES} bootstrap resamples, RNG seed {RNG_SEED}")
    print(f"Saved {len(summary)} summaries and {len(paired)} comparisons in {folder}")


if __name__ == "__main__":
    main()
