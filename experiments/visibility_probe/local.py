"""Measure exact shadow-query counts on two logical BVH partitions in one CPU process."""
from __future__ import annotations

import argparse
import csv
import io
import os
from pathlib import Path
import subprocess
import tempfile

from experiments.catalog import select

from . import DEFAULT_VIEWS

PROJECT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New CSV file")
    parser.add_argument("--views", nargs="+", help="Names from experiments.catalog")
    parser.add_argument("--seed", type=int, default=8293)
    parser.add_argument("--width", type=int, default=96)
    parser.add_argument("--height", type=int, default=54)
    parser.add_argument("--spp", type=int, default=4)
    parser.add_argument("--cxx", default=os.environ.get("CXX", "g++"))
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Choose a new output file")
    if min(args.width, args.height, args.spp) < 1 or max(args.width, args.height, args.spp) > 65536:
        parser.error("Width, height and samples must be in [1, 65536]")
    if not 0 <= args.seed < 2**32:
        parser.error("Expected an unsigned 32-bit seed")
    source = Path(__file__).resolve().parent
    scenes = select(args.views or DEFAULT_VIEWS)
    rows = []
    with tempfile.TemporaryDirectory() as work:
        binary = Path(work) / ("probe.exe" if os.name == "nt" else "probe")
        subprocess.run([args.cxx, "-std=c++17", "-O3", "-ffp-contract=off", "-I",
                        str(PROJECT / "native"), str(source / "probe.cpp"), "-o", str(binary)],
                       check=True)
        for name, scene in scenes.items():
            settings = dict(width=args.width, height=args.height, spp=args.spp,
                            seed=args.seed, triangles=scene.triangle_count)
            params = " ".join(map(str, settings.values()))
            data = f"{scene.mesh.local_path()}\n{params}\n{scene.payload}\n"
            proc = subprocess.run([str(binary)], input=data, text=True, stdout=subprocess.PIPE,
                                  check=True)
            data_rows = list(csv.DictReader(io.StringIO(proc.stdout)))
            if len(data_rows) != 8 or any(int(r["false_skips"]) for r in data_rows):
                raise ValueError(f"{name}: incomplete data or inconsistent visibility")
            for row in data_rows:
                rows.append(dict(view=name, scene_sha256=scene.sha256, **settings, **row))
            print(name, "queries", ", ".join(f"{r['policy']}={r['queries']}" for r in data_rows),
                  flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
