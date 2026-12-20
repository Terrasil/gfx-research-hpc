"""Recompute the image audit from saved linear pixels without a renderer or assets."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

from experiments.catalog import NAMES
from experiments.progressive import merge
from gfxhpc.config import SCENES
from gfxhpc.images import PIXEL_BYTES, rmse
from gfxhpc.records import write_json


def read_image(path: Path, size: int, expected: str) -> bytes:
    if path.stat().st_size != size:
        raise ValueError(f"Incorrect image size in {path.name}")
    image = path.read_bytes()
    if hashlib.sha256(image).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch in {path.name}")
    return image


def check_run(directory: Path) -> dict:
    meta = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if meta["schema"] != "payoff-1" or meta["status"] != "complete":
        raise ValueError("A completed payoff experiment is required")
    if not (directory / "linear").is_dir():
        raise ValueError("Missing pixels. Run the study with --save-linear")
    length = meta["width"] * meta["height"] * PIXEL_BYTES
    methods = meta["methods"]
    if any(name not in (*SCENES, *NAMES) for name in meta["views"]):
        raise ValueError("Unrecognized view")
    if any(type(seed) is not int for seed in meta["seeds"]):
        raise ValueError("Invalid trial seed")
    expected = {
        (view, seed, method, repeat)
        for view in meta["views"]
        for seed in meta["seeds"]
        for method in methods
        for repeat in range(1, meta["repeats"] + 1)
    }
    records = {}
    with (directory / "trials.csv").open(encoding="utf-8", newline="") as stream:
        for record in csv.DictReader(stream):
            key = (record["view"], int(record["seed"]), record["method"], int(record["repeat"]))
            if key not in expected or key in records:
                raise ValueError(f"Unexpected or duplicate measurement {key}")
            records[key] = record
    if len(expected) != len(records):
        raise ValueError("Missing measurement")

    largest = 0.0
    count = 0
    for view in meta["views"]:
        folder = directory / "linear" / view
        refs = meta["audits"][view]["references"]
        seeds = {row["seed"] for row in refs}
        if len(seeds) != 2 or not all(type(s) is int for s in seeds) or seeds.intersection(meta["seeds"]):
            raise ValueError("Invalid audit seeds")
        a, b = [
            read_image(folder / f"reference-{row['seed']}.rgb32f", length, row["sha256"])
            for row in refs
        ]
        target = merge(a, b, 1, 1)
        for seed in meta["seeds"]:
            for name in methods:
                first = records[view, seed, name, 1]
                spp = int(first["spp"])
                fixed = f"fixed-{spp}"
                if name not in ("reuse", "restart", "adaptive", fixed) or fixed not in methods:
                    raise ValueError("Unknown sampling policy or sample count")
                image = read_image(folder / f"{seed}-{name}.rgb32f", length, first["sha256"])
                error = rmse(image, target)
                for repeat in range(1, meta["repeats"] + 1):
                    row = records[view, seed, name, repeat]
                    if (row["sha256"] != first["sha256"] or int(row["spp"]) != spp
                            or row["passed"] != str(error <= meta["limit"])
                            or not math.isclose(error, float(row["rmse"]), abs_tol=1e-12)):
                        raise ValueError(f"Inconsistent audit for {view}, {seed}, {name}")
                if name != fixed:
                    direct = read_image(
                        folder / f"{seed}-{fixed}.rgb32f", length,
                        records[view, seed, fixed, 1]["sha256"],
                    )
                    difference = rmse(image, direct)
                    largest = max(largest, difference)
                    if name == "restart" and image != direct:
                        raise ValueError("Restart differs from the direct render")
                    # Different orders of float32 addition may change the last bits.
                    scale = max(1.0, rmse(direct, bytes(length)))
                    if difference > 2.0**-23 * spp * scale:
                        raise ValueError(f"Sample reconstruction differs for {view}, {seed}, {name}")
                count += 1
    return {
        "verified_images": count,
        "verified_trials": len(records),
        "max_rmse_vs_same_spp": largest,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--save", action="store_true", help="Write verification.json")
    args = parser.parse_args()
    result = check_run(args.directory)
    if args.save:
        write_json(args.directory / "verification.json", result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
