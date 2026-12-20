"""Reproduce the two-rank shadow visibility study in a new output directory."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent
PROJECT = SOURCE.parents[2]
BATCHES = (64, 4096, 16)


def build(stage: Path) -> Path:
    suffix = ".exe" if os.name == "nt" else ""
    target = "shadow" + suffix
    wrapper = os.environ.get("MPICXX")
    if os.environ.get("GFXHPC_MSMPI_NATIVE") == "1":
        from tools.msmpi import build as build_msmpi
        build_msmpi(SOURCE / "main.cpp", stage / target, standard=20)
    elif shutil.which("cmake"):
        config = ["cmake", "-S", str(SOURCE), "-B", str(stage), "-DCMAKE_BUILD_TYPE=Release"]
        if wrapper:
            config.append("-DCMAKE_CXX_COMPILER=" + (shutil.which(wrapper) or wrapper))
        subprocess.run(config, cwd=stage, check=True)
        subprocess.run(["cmake", "--build", str(stage), "--config", "Release",
                        "--target", "shadow"], cwd=stage, check=True)
    else:
        subprocess.run([wrapper or "mpicxx", "-std=c++20", "-O3", "-DNDEBUG",
                        "-DOMPI_SKIP_MPICXX=1", "-DMPICH_SKIP_MPICXX=1",
                        str(SOURCE / "main.cpp"), "-o", target], cwd=stage, check=True)
    for path in (stage / target, stage / "Release" / target):
        if path.is_file():
            return path
    raise FileNotFoundError(f"Build did not create {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--out", required=True, type=Path, help="New folder outside GFX")
    parser.add_argument("--seeds", default=48, type=int, help="48 for the study, 2 for a smoke run")
    args = parser.parse_args()
    out = args.out.resolve()
    if out.is_relative_to(PROJECT):
        parser.error("Choose an output directory outside gfx-research-hpc.")
    if out.exists():
        parser.error(f"Output directory already exists: {out}")
    if not 2 <= args.seeds <= 10000:
        parser.error("Expected between 2 and 10000 paired seeds.")
    mpi = os.environ.get("MPIEXEC", "mpiexec")
    flags = shlex.split(os.environ.get("MPIEXEC_FLAGS", ""))
    if not shutil.which(mpi):
        parser.error("Install MPI or set MPIEXEC to the MPI launcher.")
    if (os.environ.get("GFXHPC_MSMPI_NATIVE") != "1" and not shutil.which("cmake")
            and not shutil.which(os.environ.get("MPICXX", "mpicxx"))):
        parser.error("Install CMake or provide an MPI C++ compiler via MPICXX.")
    try:
        import numpy
        from shapely import Polygon, area, box, intersection
    except ImportError as exc:
        parser.error(f"NumPy and Shapely 2.x are required. {exc}")

    def analyze(script: str, *params: str) -> None:
        # Keep the independent geometry and payload assertions enabled.
        env = os.environ.copy()
        env.pop("PYTHONOPTIMIZE", None)
        subprocess.run([sys.executable, "-B", str(SOURCE / script), *params],
                       cwd=out, env=env, check=True)

    with tempfile.TemporaryDirectory(prefix="gfx-shadow-") as work:
        binary = build(Path(work))
        out.mkdir(parents=True, exist_ok=False)
        for size in BATCHES:
            batch = f"batch{size}"
            subprocess.run([mpi, *flags, "-n", "2", str(binary), batch,
                            str(args.seeds), str(size)], cwd=out, check=True)
            analyze("summarize.py", batch)
    analyze("check.py", ".")
    analyze("packets.py")
    analyze("report.py", ".", "ShadowPilot.html")
    print(out / "ShadowPilot.html")


if __name__ == "__main__":
    main()
