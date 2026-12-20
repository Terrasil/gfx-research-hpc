"""Check optional study dependencies without importing MPI into the coordinator."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WINDOWS = os.name == "nt"


def _find(env, key, default):
    name = env.get(key, default).strip().strip('"')
    path = shutil.which(name, path=env.get("PATH", "")) if name else None
    if not path and WINDOWS and key == "MPIEXEC" and key not in env:
        folders = []
        if env.get("MSMPI_BIN"):
            folders.append(Path(env["MSMPI_BIN"].strip('"')))
        for variable in ("ProgramW6432", "ProgramFiles"):
            folders.append(Path(env.get(variable, "C:/Program Files")) / "Microsoft MPI" / "Bin")
        for folder in folders:
            candidate = folder / "mpiexec.exe"
            if candidate.is_file():
                path = str(candidate)
                break
    if path:
        # Keep the symlink name. Some MPI wrappers use argv[0] to choose C or C++.
        env[key] = str(Path(path).absolute())
    return bool(path)


def _works(command, env, cwd=None):
    try:
        job = subprocess.run(
            command, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
        )
        return job.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _can_link(compiler, env):
    if Path(compiler).stem.lower() in {"cl", "clang-cl"}:
        return False
    with tempfile.TemporaryDirectory(prefix="gfx-mpi-") as work:
        source = Path(work) / "probe.cpp"
        source.write_text(
            "#include <mpi.h>\nint main(int argc, char **argv) {"
            " MPI_Init(&argc, &argv); return MPI_Finalize(); }\n", encoding="ascii",
        )
        return _works([compiler, "-std=c++17", "-ffp-contract=off", source.name,
                       "-o", "probe.exe" if WINDOWS else "probe"], env, work)


def probe(env: dict[str, str]) -> dict[str, str]:
    """Resolve executables in the supplied child environment and return missing capabilities."""
    missing = {}
    env.pop("GFXHPC_MSMPI_NATIVE", None)
    if not _find(env, "MPIEXEC", "mpiexec"):
        missing["launcher"] = "Brak mpiexec. Sprawdź PATH lub ustaw MPIEXEC na plik mpiexec.exe."
    else:
        try:
            shlex.split(env.get("MPIEXEC_FLAGS", ""))
        except ValueError:
            missing["launcher"] = "Nieprawidłowy cudzysłów lub znak ucieczki w MPIEXEC_FLAGS."
    if not _find(env, "MPICXX", "mpicxx"):
        from tools import msmpi
        if WINDOWS and "MPICXX" not in env and "launcher" not in missing and msmpi.available(env):
            env["GFXHPC_MSMPI_NATIVE"] = "1"
        elif WINDOWS:
            missing["compiler"] = ("Brak kompilatora MPI C++. Sprawdź MS-MPI SDK i MSVC x64 "
                                   "lub ustaw MPICXX na zgodny kompilator MPI.")
        else:
            missing["compiler"] = "Brak mpicxx. Wskaż kompilator MPI C++ przez MPICXX."
    elif not _can_link(env["MPICXX"], env):
        missing["compiler"] = "MPICXX nie zbudował programu MPI C++17. Sprawdź mpi.h i biblioteki MPI."

    checks = {
        "python": ("import mpi4py; mpi4py.rc.initialize = False; from mpi4py import MPI",
                   "Nie można załadować mpi4py.MPI. Sprawdź mpi4py i bibliotekę MPI dla tego Pythona."),
        "numpy": ("import numpy", "Nie można załadować NumPy."),
        "shapely": ("from shapely import Polygon, area, box, intersection",
                    "Nie można załadować funkcji wymaganych przez ShadowPilot z Shapely 2.x."),
    }
    for key, (code, message) in checks.items():
        if not _works([sys.executable, "-B", "-c", code], env):
            missing[key] = message
    return missing
