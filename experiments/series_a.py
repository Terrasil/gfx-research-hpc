"""Reproduce the original four-camera CPU study and derive its fixed budgets."""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import math
from pathlib import Path

from gfxhpc.records import write_json

from . import stop_probe

FIXED = (4, 8, 10, 12, 16)
PROFILE = stop_probe.ProbeProfile(
    views={
        "platform-control": ("subway-platform", (0.0, 0.0, 0.0)),
        "platform-moved": ("subway-platform", (0.0, 0.0, 0.75)),
        "bistro-moved": ("bistro-interior", (0.15, 0.0, 0.0)),
        "emerald-moved": ("emerald-square", (0.0, 0.0, -0.5)),
    },
    methods=tuple(f"fixed-{n}" for n in FIXED) + ("reuse", "reuse20", "gate"),
    seeds=(42611, 42727, 42923, 43237, 43457, 43597, 43753, 43933),
    refs=(9901201, 9913457),
    warm=753019,
    order=926457,
)


def budgets(rows) -> dict[str, int | None]:
    """Smallest tested fixed SPP meeting the RMSE limit for every seed, or null."""
    expected = set(itertools.product(PROFILE.views, PROFILE.seeds, PROFILE.methods))
    eligible = {view: set(FIXED) for view in PROFILE.views}
    for row in rows:
        key = row["view"], int(row["seed"]), row["method"]
        if key not in expected:
            raise ValueError(f"Unexpected or duplicate measurement {key}")
        expected.remove(key)
        error = float(row["rmse"])
        passed = error <= stop_probe.LIMIT
        if not math.isfinite(error) or error < 0 or str(passed) != str(row["passed"]):
            raise ValueError(f"Inconsistent quality measurement {key}")
        if row["method"].startswith("fixed-"):
            spp = int(row["spp"])
            if row["method"] != f"fixed-{spp}":
                raise ValueError(f"Invalid fixed sample count {key}")
            if not passed:
                eligible[row["view"]].discard(spp)
    if expected:
        raise ValueError(f"Missing {len(expected)} paired measurements")
    return {view: min(counts, default=None) for view, counts in eligible.items()}


def run(out: Path) -> None:
    args = argparse.Namespace(
        out=out, views=tuple(PROFILE.views), seeds=len(PROFILE.seeds),
        width=64, height=36, backend="cpu", threads=7, energy_source=[],
        repeats=3, ref_spp=256, save_linear=True,
    )
    stop_probe.perform(args, profile=PROFILE)
    with (out / "paired.csv").open(newline="", encoding="utf-8") as file:
        selected = budgets(csv.DictReader(file))
    write_json(out / "budgets.json", selected)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    manifest["code"]["experiments/series_a.py"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    manifest["series"] = "A"
    write_json(out / "manifest.json", manifest)
    print(out / "budgets.json")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New result directory")
    run(parser.parse_args().out)


if __name__ == "__main__":
    main()
