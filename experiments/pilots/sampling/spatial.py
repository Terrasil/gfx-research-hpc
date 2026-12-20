"""Replay a per-pixel allocation at a fixed path budget. No wall times inferred.

The historical map comes from three earlier four-sample frames of exactly the
same view. Online selection uses four current samples that also enter the final
estimate, so this policy can bias the pixel means. The shifted map is a control.
"""
from __future__ import annotations

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean, median

import numpy as np


HISTORY = (514, 515, 516)
THRESHOLD = 0.14
ORDER_SEED = 17387


def variance_score(images):
    """Trace of the sample covariance of equal-length batches, per pixel."""
    return np.var(images, axis=0, ddof=1, dtype=np.float64).sum(axis=-1)


def allocate(scores):
    """Half the pixels get 4 spp, one quarter 8 spp, one quarter 16 spp."""
    size = scores.size
    if size % 4 or not np.isfinite(scores).all():
        raise ValueError("Invalid spatial scores or frame dimensions")
    tie_break = np.random.default_rng(ORDER_SEED).permutation(size)
    indices = np.lexsort((tie_break, scores.ravel()))
    counts = np.full(size, 8, dtype=np.uint8)
    counts[indices[: size // 2]] = 4
    counts[indices[3 * size // 4 :]] = 16
    return counts.reshape(scores.shape)


def export_maps(old, destination):
    info = json.loads((old / "manifest.json").read_text())
    if info["depth"] != 3 or info["algorithm"] != "path":
        raise ValueError("Expected historical path tracing at depth three")
    shape = (info["height"], info["width"], 3)
    with (old / "trials.csv").open(newline="") as stream:
        hashes = {(r["view"], int(r["seed"])): r["sha256"]
                  for r in csv.DictReader(stream) if r["method"] == "fixed-4"}
    archive = {"seeds": np.array(HISTORY)}
    for view in info["views"]:
        frames = []
        for seed in HISTORY:
            file = old / "linear" / view / f"{seed}-fixed-4.rgb32f"
            raw = file.read_bytes()
            if sha256(raw).hexdigest() != hashes[view, seed]:
                raise ValueError(f"History checksum mismatch in {file}")
            frames.append(np.frombuffer(raw, dtype="<f4").reshape(shape))
        archive[view] = allocate(variance_score(frames))
        archive[view + "_hash"] = np.array(info["audits"][view]["scene"])
    np.savez_compressed(destination, **archive)


def read_frames(data, view, rows):
    frames = {}
    with np.load(data / f"{view}.npz", allow_pickle=False) as images:
        for record in rows:
            if record["view"] != view:
                continue
            role = record["role"]
            if role not in {"ref", "grid", "reuse"}:
                continue
            depth = 6 if role == "ref" else 3
            if int(record["depth"]) != depth:
                continue
            pixels = images[record["key"]]
            if sha256(pixels.tobytes()).hexdigest() != record["sha256"]:
                raise ValueError(f"Frame checksum mismatch in {view}")
            seed = int(record["seed"])
            if int(record["render_seed"]) != seed:
                raise ValueError("Wrong render seed")
            key = (seed, role, int(record["count"]), int(record["offset"]))
            if key in frames:
                raise ValueError(f"Duplicate frame {key}")
            frames[key] = pixels.astype(np.float64)
    return frames


def rmse(pixels, ref):
    return float(np.sqrt(np.mean((pixels - ref) ** 2)))


def evaluate_view(data, info, view, rows, history):
    frames = read_frames(data, view, rows)
    refs = [frames[seed, "ref", 128, 0] for seed in info["references"]]
    if len(refs) != 2 or set(info["references"]) & set(info["seeds"]):
        raise ValueError("Expected two independent references")
    ref = np.mean(refs, axis=0)
    if ref.shape[:2] != history.shape:
        raise ValueError("Historical map has a different resolution")
    shift = tuple(n // 2 for n in history.shape)
    shifted = np.roll(history, shift, axis=(0, 1))
    for seed in info["seeds"]:
        grid = {n: frames[seed, "grid", n, 0] for n in (4, 8, 16)}
        base = rmse(grid[8], ref)
        pilot = [frames[seed, "reuse", 2, offset] for offset in (0, 2)]
        if not np.allclose(np.mean(pilot, axis=0), grid[4], rtol=2e-6, atol=1e-7):
            raise ValueError("Pilot is not the initial four samples")
        maps = {
            "uniform": np.full_like(history, 8),
            "history": history,
            "shifted": shifted,
            "online": allocate(variance_score(pilot)),
        }
        for method, counts in maps.items():
            paths = int(counts.sum())
            if paths != 8 * counts.size or not np.isin(counts, [4, 8, 16]).all():
                raise ValueError("Invalid path budget")
            pixels = grid[8].copy()
            for n in (4, 16):
                selected = counts == n
                pixels[selected] = grid[n][selected]
            error = rmse(pixels, ref)
            yield dict(view=view, seed=seed, method=method, paths=paths, rmse=error,
                       uniform_rmse=base, passed=int(error <= THRESHOLD),
                       gain_pct=100 * (1 - error / base), win=int(error < base))


def summarize(pairs):
    views = list(dict.fromkeys(row["view"] for row in pairs))
    methods = list(dict.fromkeys(row["method"] for row in pairs))
    for view in [*views, "ALL"]:
        for method in methods:
            cases = [row for row in pairs if row["method"] == method
                     and (view == "ALL" or row["view"] == view)]
            errors = [row["rmse"] for row in cases]
            yield dict(view=view, method=method, cases=len(cases), mean_rmse=mean(errors),
                       median_rmse=median(errors), passed=sum(row["passed"] for row in cases),
                       wins_vs_uniform=sum(row["win"] for row in cases),
                       median_gain_pct=median(row["gain_pct"] for row in cases),
                       passed_0112=sum(e <= 0.112 for e in errors),
                       passed_0168=sum(e <= 0.168 for e in errors))


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def analyze(data, maps, out):
    info = json.loads((data / "manifest.json").read_text())
    if info["status"] != "complete":
        raise ValueError("Incomplete trial")
    with (data / "times.csv").open(newline="") as file:
        rows = list(csv.DictReader(file))
    pairs = []
    with np.load(maps, allow_pickle=False) as archive:
        if set(archive["seeds"]) & set(info["seeds"] + info["references"]):
            raise ValueError("Historical and evaluation seeds must be disjoint")
        for view, meta in info["scenes"].items():
            if archive[view + "_hash"].item() != meta["scene"]:
                raise ValueError(f"Historical view changed for {view}")
            pairs.extend(evaluate_view(data, info, view, rows, archive[view]))
    out.mkdir(exist_ok=True, parents=True)
    write_csv(out / "spatial_pairs.csv", pairs)
    write_csv(out / "spatial_summary.csv", list(summarize(pairs)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    tasks = parser.add_subparsers(dest="task", required=True)
    build = tasks.add_parser("export")
    build.add_argument("old", type=Path)
    build.add_argument("maps", type=Path)
    replay = tasks.add_parser("analyze")
    replay.add_argument("data", type=Path)
    replay.add_argument("maps", type=Path)
    replay.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.task == "export":
        export_maps(args.old, args.maps)
    else:
        analyze(args.data, args.maps, args.out)
