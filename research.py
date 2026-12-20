"""Single entry point for the research appendix. Python 3.11+ (64 bit)."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import traceback
from zipfile import ZIP_DEFLATED, ZipFile

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parent
BASE = PROJECT.parent
RUNTIME = BASE / "hiphpclib" / "src"
BUILD = Path(os.environ.get("GFXHPC_BUILD_DIR", BASE / "build")).resolve()
RESULTS = Path(os.environ.get("GFXHPC_RESULTS", BASE / "WYNIKI")).resolve()
ASSETS = Path(os.environ.get("GFXHPC_ASSETS", BASE / "assets")).resolve()
PY = [sys.executable, "-B", "-u"]
COMMANDS = {
    "list": "Lista badań i testów",
    "check": "Sprawdzenie bibliotek, modeli i sum SHA-256",
    "check-all": "Kontrola sześciu ujęć oraz gotowości do testów MPI",
    "all": "Zbiorcza sesja badań z podsumowaniem. Brak MPI nie blokuje CPU.",
    "tests": "Testy lokalne GFX, HIPHPCLib i natywnego renderera C++",
    "mpi": "Testy integracyjne MPI, wymagają mpi4py i NumPy",
    "hpc01": "HPC-01, pomiary CPU i kontrola obrazów",
    "hpc02": "HPC-02, urządzenia CPU i GPU, próba AXPY na dostępnych GPU HIP",
    "transfer": "Przesunięte kamery, sprawdzenie budżetu próbek",
    "visibility": "Widoczność na trzech ujęciach, dwa ziarna",
    "visibility-mpi": "Widoczność na trzech ujęciach z komunikacją MPI",
    "series-a": "Seria A na czterech ujęciach, wymaga też Emerald Square",
    "historical": "Seria A i widoczność na sześciu ujęciach, wymaga MPI i pełnych danych",
    "sampling": "Wcześniejszy pilotaż próbkowania, wymaga NumPy i pełnych danych",
    "shadows": "Wcześniejszy ShadowPilot, wymaga MPI, NumPy i Shapely",
    "recount": "Kontrola i przeliczenie archiwum WYNIK-CPU (podaj ścieżkę ZIP)",
    "audit": "Weryfikacja historycznej serii i MPI (podaj katalog results)",
    "start": "Testy lokalne, potem HPC-01",
    "local": "Testy, HPC-02, HPC-01, transfer i widoczność bez MPI",
}
GROUPS = {
    "all": ("tests", "hpc02", "hpc01", "transfer", "visibility", "historical", "sampling",
            "mpi", "visibility-mpi", "shadows"),
    "start": ("tests", "hpc01"),
    "local": ("tests", "hpc02", "hpc01", "transfer", "visibility"),
}
NEED_WORKER = {"tests", "mpi", "hpc01", "transfer", "series-a", "historical", "sampling"}


def configure():
    roots = [str(PROJECT), str(RUNTIME)]
    for path in (RUNTIME / "hiphpclib/process.py", PROJECT / "experiments/__init__.py",
                 PROJECT / "gfxhpc/__init__.py", PROJECT / "native/cpu.cpp"):
        if not path.is_file():
            raise FileNotFoundError(f"Ustaw oba repozytoria obok siebie. Brak pliku {path}")
    sys.path[:0] = roots
    previous = os.environ.get("PYTHONPATH")
    os.environ.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                      PYTHONPATH=os.pathsep.join(roots + ([previous] if previous else [])),
                      GFXHPC_ASSETS=str(ASSETS), GFXHPC_BUILD_DIR=str(BUILD))
    return os.environ.copy()


def check_models(*, full=False):
    from experiments import cpu_pilot
    from experiments.catalog import NAMES, select
    manifest = "all-inputs.json" if full else "pilot-inputs.json"
    hashes = json.loads((PROJECT / "configs" / manifest).read_text(encoding="utf-8"))
    for name, expected in hashes.items():
        path = ASSETS / name
        if not path.is_file():
            raise FileNotFoundError(f"Brak {path}. Sprawdź katalog modeli lub ustaw GFXHPC_ASSETS.")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"Niezgodne dane pilotażu w {path}")
    if full:
        select(NAMES)
    else:
        cpu_pilot.check_models()


def call(command, env, log, cwd=PROJECT):
    with subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                          errors="replace") as proc:
        for line in proc.stdout:
            print(line, end="", flush=True)
            log.write(line)
            log.flush()
        if proc.wait():
            raise RuntimeError(f"Proces zakończył się kodem {proc.returncode}.")


def build(env, log, *, tests):
    from tools.cpu_build import compiler_path, WORKER
    try:
        compiler = compiler_path(env)
    except RuntimeError as err:
        print(str(err))
        compiler = None
    choices = [compiler] if compiler else []
    if os.name == "nt":
        for directory in ("C:/msys64/ucrt64/bin", "C:/msys64/mingw64/bin",
                          "C:/mingw64/bin", "C:/Strawberry/c/bin"):
            other = Path(directory)/"g++.exe"
            if other.is_file() and other not in choices:
                choices.append(other)
    if shutil.which("cmake"):
        choices.append(None)
    if not choices:
        raise RuntimeError("Brak g++ lub narzędzi CMake z kompilatorem C++17.")
    for compiler in choices:
        fresh = env.copy()
        if compiler:
            fresh["CXX"] = str(compiler)
            fresh["PATH"] = str(compiler.parent) + os.pathsep + fresh.get("PATH","")
        else:
            fresh.pop("CXX", None)
        command = [sys.executable, "-B", "-u", "-m", "tools.cpu_build"]
        if tests:
            command.append("--tests")
        if not compiler:
            command.append("--cmake")
        print("Próba kompilacji przez " + (str(compiler) if compiler else "CMake"))
        try:
            call(command, fresh, log)
            if not (BUILD / "bin" / WORKER).is_file():
                raise RuntimeError("Brak programu CPU po kompilacji.")
            return fresh
        except (RuntimeError, OSError) as exc:
            print(f"Ta próba kompilacji nie powiodła się. {exc}")
    raise RuntimeError("Żaden dostępny kompilator nie zbudował programu CPU.")


def run_cpu(env, log, stamp, destination):
    from experiments import cpu_pilot
    folder = destination / ("CPU-" + stamp)
    threads = cpu_pilot.thread_count(os.cpu_count())
    call([*PY, "-m", *cpu_pilot.probe_arguments(folder, threads)], env, log)
    report = cpu_pilot.verify(
        folder,
        launcher_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        build_script_sha256=hashlib.sha256((PROJECT / "tools/cpu_build.py").read_bytes()).hexdigest(),
    )
    print(report, flush=True)
    print(report, file=log, flush=True)
    archive = destination / f"WYNIK-CPU-{stamp}.zip"
    files = cpu_pilot.RESULT_FILES
    with ZipFile(archive, "x", compression=ZIP_DEFLATED) as z:
        for name in files:
            z.write(folder / name, name)
    with ZipFile(archive) as z:
        if z.testzip() is not None or set(z.namelist()) != set(files):
            raise ValueError(f"Błąd archiwum {archive}")
    return archive


def execute(task, env, log, stamp, source, destination=None):
    if destination is None:
        destination = RESULTS

    def module(name, *args):
        call([*PY, "-m", "experiments." + name, *map(str, args)], env, log)

    if task == "tests":
        call([*PY, "-m", "unittest", "discover", "-s", "tests", "-v"], env, log)
    elif task == "mpi":
        for script in ("mpi_tasks", "mpi_smoke", "mpi_terrain"):
            call([*PY, str(PROJECT / "tests" / (script + ".py"))], env, log)
    elif task == "hpc01":
        return run_cpu(env, log, stamp, destination)
    elif task == "hpc02":
        report = destination / f"URZADZENIA-{stamp}.txt"
        module("devices", "--out", report)
        return report
    elif task in {"recount", "audit"}:
        module("recount" if task == "recount" else "historical_audit", source)
    else:
        name = "historical" if task.startswith("historical-") else task
        folder = destination / (name + "-" + stamp)
        if task in {"sampling", "shadows"}:
            module(f"pilots.{task}.launch", "--out", folder)
        elif task in {"transfer", "series-a"}:
            module(task.replace("-", "_"), "--out", folder)
        elif name in {"visibility", "visibility-mpi", "historical"}:
            if task != "historical-mpi":
                folder.mkdir()
            views = []
            if name == "historical":
                from experiments.catalog import NAMES
                views = ["--views", *NAMES]
                if task != "historical-mpi":
                    module("series_a", "--out", folder / "stop")
            if task not in {"visibility-mpi", "historical-mpi"}:
                for filename, seed in (("visibility", 8293), ("visibility-check", 12973)):
                    module("visibility_probe.local", "--seed", seed,
                           "--out", folder / (filename + ".csv"), *views)
            if task == "historical-local":
                module("historical_audit", folder, "--local-only")
            if task not in {"visibility", "historical-local"}:
                module("visibility_probe.distributed", "--out", folder / "mpi.csv", *views)
            if task in {"historical", "historical-mpi"}:
                module("historical_audit", folder, "--create-summary")
                module("historical_audit", folder)
        else:
            raise ValueError(f"Unknown experiment {task}")
        return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("command", nargs="?", choices=COMMANDS, default="list")
    parser.add_argument("source", type=Path, nargs="?")
    args = parser.parse_args()
    task = args.command
    if task in {"recount", "audit"} and not args.source:
        parser.error("Podaj plik ZIP lub katalog wyników do analizy.")
    if (task in {"recount", "audit"}) != (args.source is not None):
        parser.error("Dodatkowa ścieżka jest wymagana tylko dla recount i audit.")
    if task == "list":
        for key, desc in COMMANDS.items():
            print(f"{key:16} {desc}")
        return
    if sys.version_info < (3, 11) or sys.maxsize < 2**32:
        parser.error("Potrzebny jest 64-bitowy Python 3.11 lub nowszy.")
    for output in (BUILD, RESULTS):
        if any(output.is_relative_to(code) for code in (PROJECT, RUNTIME.parent, ASSETS)):
            parser.error(f"Wybierz katalog roboczy poza repozytoriami i danymi. Podano {output}")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    RESULTS.mkdir(exist_ok=True, parents=True)
    from tools.batch import Batch, requirements, run_batch
    from tools.mpi_support import probe
    steps = GROUPS.get(task, (task,))
    batch = None
    if task == "all":
        steps = tuple("historical-local" if step == "historical" else step for step in steps)
        steps = (*steps, "historical-mpi")
        batch = Batch(RESULTS, stamp, steps)
    destination = batch.root if batch else RESULTS
    logpath = destination / f"LOG-{task}-{stamp}.txt"
    with logpath.open("x", encoding="utf-8") as log:
        def note(text):
            print(text, flush=True)
            print(text, file=log, flush=True)

        note(f"Log    {logpath}")
        try:
            env = configure()
            source = args.source.resolve() if args.source else None
            for label, path in (("Python", sys.executable), ("GFX", PROJECT), ("HIPHPCLib", RUNTIME),
                                ("Modele", ASSETS), ("Kompilacja", BUILD), ("Wyniki", destination)):
                note(f"{label:<12} {path}")
            missing = {}
            if task in {"check-all", "all", "mpi", "visibility-mpi", "shadows", "historical", "sampling"}:
                missing = probe(env)
                if batch or task == "check-all":
                    stages = steps if batch else ("mpi", "visibility-mpi", "shadows", "sampling")
                    for stage in stages:
                        reason = requirements(stage, missing, env)
                        if reason:
                            note(f"[{stage}] Niedostępne. {reason}")
                        elif task == "check-all":
                            note(f"[{stage}] Znaleziono wymagane narzędzia.")
                else:
                    reason = requirements(task, missing, env)
                    if reason:
                        note(reason)
                        raise RuntimeError(f"{task} | {reason}")
            full = task in {"all", "check-all", "historical", "sampling"}
            if full or set(steps) & {"check", "transfer", "hpc01", "visibility", "visibility-mpi"}:
                check_models(full=full)
                note("Modele i skróty SHA-256 zgodne z protokołem.")
            if task in {"check", "check-all"}:
                return
            if task == "series-a":
                from experiments.catalog import select
                select(("subway-platform", "bistro-interior", "emerald-square"))
            if NEED_WORKER.intersection(steps):
                env = build(env, log, tests="tests" in steps)

            def run(step):
                label = {"historical-local": "Seria A i lokalna widoczność na sześciu ujęciach",
                         "historical-mpi": "Widoczność MPI na sześciu ujęciach i audyt porównawczy"}
                note(f"[{step}] {label.get(step) or COMMANDS[step]}")
                output = execute(step, env, log, stamp, source, destination)
                if output:
                    note(f"Zapisano    {output}")
            if batch:
                return run_batch(batch, missing, env, run, note, log)
            for step in steps:
                run(step)
            note("Zakończono. Szczegóły w pliku " + str(logpath))
        except Exception:
            traceback.print_exc(file=log)
            raise


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(f"Błąd wykonania. {error}", file=sys.stderr)
        sys.exit(1)
