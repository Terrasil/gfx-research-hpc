"""Measure the shadow stage with two homogeneous MPI ranks on the same host."""
import argparse
import csv
import io
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from experiments.catalog import select

from . import DEFAULT_VIEWS

PROJECT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--views", nargs="+")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Choose a new output file")
    source = Path(__file__).resolve().parent
    scenes = select(args.views or DEFAULT_VIEWS)
    with tempfile.TemporaryDirectory() as work:
        binary = Path(work) / ("mpi_probe.exe" if os.name == "nt" else "mpi_probe")
        if os.environ.get("GFXHPC_MSMPI_NATIVE") == "1":
            from tools.msmpi import build
            build(source / "mpi.cpp", binary, include=PROJECT / "native")
        else:
            subprocess.run([os.environ.get("MPICXX", "mpicxx"), "-O3", "-std=c++17",
                            "-ffp-contract=off", "-I", str(PROJECT / "native"),
                            str(source / "mpi.cpp"), "-o", str(binary)], check=True)
        config = Path(work)/"scenes.txt"
        with config.open("w", encoding="utf-8") as f:
            for name, scene in scenes.items():
                print(name, scene.mesh.local_path(), scene.triangle_count, scene.payload,
                      sep="\n", file=f)
        flags = shlex.split(os.environ.get("MPIEXEC_FLAGS",""))
        job = subprocess.run([os.environ.get("MPIEXEC","mpiexec"), *flags, "-n", "2",
                              str(binary), str(config)], stdout=subprocess.PIPE,
                             text=True, check=True)
    rows = list(csv.DictReader(io.StringIO(job.stdout)))
    if len(rows) != len(scenes)*150 or {r["view"] for r in rows} != set(scenes):
        raise RuntimeError("Incomplete MPI result")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8", newline="") as out:
        out.write(job.stdout)


if __name__ == "__main__":
    main()
