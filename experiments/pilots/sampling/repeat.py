"""Run the historical CPU grid, rotation study and follow-up checks."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

from .recheck import recheck, HERE


def check_inputs():
    from experiments.catalog import VIEWS, load_view
    from gfxhpc.build import binary

    if not binary("cpu").is_file():
        raise FileNotFoundError(f"Build the CPU worker first: {binary('cpu')}")
    history = json.loads((HERE / "history.json").read_text(encoding="utf-8"))
    with np.load(HERE / "maps.npz", allow_pickle=False) as archive:
        for view in VIEWS:
            scene = load_view(view.name)
            if not (scene.sha256 == archive[view.name + "_hash"].item()
                    == history[view.name]["scene"]):
                raise ValueError(f"Scene differs from historical observations: {view.name}")


def build_map_worker(project, folder, compiler):
    suffix = ".exe" if os.name == "nt" else ""
    worker = folder / ("map_worker" + suffix)
    if Path(compiler).stem.lower() in {"cl", "clang-cl"}:
        command = [compiler, "/nologo", "/O2", "/EHsc", "/std:c++17", "/fp:precise",
                   "/I" + str(project / "native"), str(HERE / "map_worker.cpp"), "/Fe" + str(worker)]
    else:
        command = [compiler, "-I", str(project / "native"), "-std=c++17",
                   "-O3", "-ffp-contract=off", "-pthread", str(HERE / "map_worker.cpp"),
                   "-o", str(worker)]
    subprocess.run(command, cwd=folder, check=True)
    subprocess.run([str(worker), "--list"], cwd=folder, check=True)
    return worker


def replay(project: Path, out: Path, compiler: str):
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE") not in (None, "", "0"):
        raise RuntimeError("Run without -O or PYTHONOPTIMIZE to enable integrity checks.")
    if out.resolve().is_relative_to(project.resolve()):
        raise ValueError("Choose a results directory outside the research repository.")
    if out.exists():
        raise FileExistsError(out)
    check_inputs()
    out.mkdir(parents=True, exist_ok=False)

    def invoke(module, *args):
        subprocess.run([sys.executable, "-B", "-u", "-m", f"{__package__}.{module}",
                        str(project), *map(str, args)], cwd=project, check=True)

    with tempfile.TemporaryDirectory(dir=out, prefix="build-") as stage:
        worker = build_map_worker(project, Path(stage), compiler)
        invoke("run", out / "data")
        invoke("motion", worker, out / "data", HERE / "maps.npz", out / "rotation")
    invoke("confirm", out / "check")
    recheck(out, out / "results")
