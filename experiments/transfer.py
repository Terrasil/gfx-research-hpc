"""HPC-01 transfer. Compare a frozen camera history with direct fixed and gate runs."""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import math
from pathlib import Path
from statistics import mean

from gfxhpc.images import rmse
from gfxhpc.records import write_csv, write_json

from . import stop_probe
from .progressive import merge

PROFILE = stop_probe.ProbeProfile(
    views={
        "peron-035": ("subway-platform", (0.0, 0.0, 0.35)),
        "peron-110": ("subway-platform", (0.0, 0.0, 1.10)),
        "bistro-030": ("bistro-interior", (0.30, 0.0, 0.0)),
    },
    methods=("fixed-4", "fixed-8", "fixed-10", "fixed-16", "gate"),
    seeds=(86131, 91639, 108517, 115633),
    refs=(148691, 156179),
    warm=190069,
    order=65497,
)
# Nearest earlier camera on the same mesh. Counts frozen using the eight seeds of series A.
HISTORY = {"peron-035": 16, "peron-110": 10, "bistro-030": 8}
WIDTH, HEIGHT, THREADS, REPEATS, REF_SPP = 64, 36, 8, 3, 256


def protocol() -> dict:
    return dict(
        nearest_spp=HISTORY, cameras=PROFILE.views, seeds=PROFILE.seeds, refs=PROFILE.refs,
        warm=PROFILE.warm, order=PROFILE.order, methods=PROFILE.methods,
        rmse_limit=stop_probe.LIMIT, factor=stop_probe.FACTOR, resolution=[WIDTH, HEIGHT],
        threads=THREADS, depth=3, ref_depth=6, ref_spp=REF_SPP, repeats=REPEATS,
        backend="cpu", history_mode="replay of fixed rows, excluding calibration and lookup",
        sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )


def compare(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Replay the preselected budgets on the exact same view and seed as every baseline."""
    expected = set(itertools.product(PROFILE.views, PROFILE.seeds, PROFILE.methods))
    paired = {}
    for row in rows:
        key = row["view"], int(row["seed"]), row["method"]
        if key not in expected:
            raise ValueError(f"Unexpected or duplicate measurement {key}")
        expected.remove(key)
        method = row["method"]
        spp, ms, error = int(row["spp"]), float(row["ms"]), float(row["rmse"])
        if not (math.isfinite(ms) and ms > 0 and math.isfinite(error) and error >= 0):
            raise ValueError(f"Invalid measurement {key}")
        if (method == "gate" and spp not in (4, 16)) or (
            method != "gate" and method != f"fixed-{spp}"
        ):
            raise ValueError(f"Invalid sample count {key}")
        passed = error <= stop_probe.LIMIT
        if str(passed) != str(row["passed"]):
            raise ValueError(f"Inconsistent quality threshold {key}")
        paired[key] = dict(row, spp=spp, ms=ms, rmse=error, passed=passed)
    if expected:
        raise ValueError(f"Missing {len(expected)} paired measurements")

    groups = {
        method: [paired[view, seed, method] for view, seed in itertools.product(
            PROFILE.views, PROFILE.seeds
        )]
        for method in PROFILE.methods
    }
    selected = [
        paired[view, seed, f"fixed-{HISTORY[view]}"]
        for view, seed in itertools.product(PROFILE.views, PROFILE.seeds)
    ]
    groups["nearest"] = selected
    baseline = mean(r["ms"] for r in groups["fixed-16"])
    report = []
    for method, group in groups.items():
        elapsed = mean(r["ms"] for r in group)
        report.append(dict(
            method=method, mode="replay" if method == "nearest" else "measured",
            cases=len(group), passed=sum(r["passed"] for r in group),
            mean_spp=mean(r["spp"] for r in group), mean_ms=elapsed,
            mean_rmse=mean(r["rmse"] for r in group), max_rmse=max(r["rmse"] for r in group),
            saved_vs_16_pct=100 * (1 - elapsed / baseline),
        ))
    return report, selected


def audit(data: Path) -> tuple[list[dict], list[dict]]:
    """Recalculate all errors from saved RGB values and check gate sample reuse."""
    meta = json.loads((data / "manifest.json").read_text(encoding="utf-8"))
    if meta["status"] != "complete" or meta["limit"] != stop_probe.LIMIT:
        raise ValueError("Incomplete or incompatible transfer run")
    with (data / "paired.csv").open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    report, selected = compare(rows)
    for view in PROFILE.views:
        folder = data / "linear" / view
        refs = [(folder / f"ref-{seed}.rgb32f").read_bytes() for seed in PROFILE.refs]
        if [hashlib.sha256(x).hexdigest() for x in refs] != meta["views"][view]["reference_sha256"]:
            raise ValueError(f"Invalid reference for {view}")
        reference = merge(*refs, 1, 1)
        for row in rows:
            if row["view"] != view:
                continue
            path = folder / f"{row['seed']}-{row['method']}.rgb32f"
            image = path.read_bytes()
            if hashlib.sha256(image).hexdigest() != row["sha256"]:
                raise ValueError(f"Corrupted image {path}")
            if abs(rmse(image, reference) - float(row["rmse"])) >= 1e-10:
                raise ValueError(f"Inconsistent error for {path}")
            if row["method"] == "gate":
                fixed = folder / f"{row['seed']}-fixed-{row['spp']}.rgb32f"
                if rmse(image, fixed.read_bytes()) >= 2e-6:
                    raise ValueError(f"Gate samples differ from the fixed budget for {path}")
    return report, selected


def run(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=False)
    write_json(out / "protocol.json", protocol())
    data = out / "data"
    args = argparse.Namespace(
        out=data, views=tuple(PROFILE.views), seeds=len(PROFILE.seeds),
        width=WIDTH, height=HEIGHT, backend="cpu", threads=THREADS, energy_source=[],
        repeats=REPEATS, ref_spp=REF_SPP, save_linear=True,
    )
    stop_probe.perform(args, profile=PROFILE)
    report, selected = audit(data)
    write_csv(out / "nearest.csv", selected)
    write_csv(out / "comparison.csv", report)
    print(out / "comparison.csv")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New result directory")
    run(parser.parse_args().out)


if __name__ == "__main__":
    main()
