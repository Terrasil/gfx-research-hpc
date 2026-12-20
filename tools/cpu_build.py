"""Build and run the CPU study offline, using the adjacent HIPHPCLib source tree."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

from gfxhpc.build import BUILD, ROOT
WORKER = "gfxhpc_cpu.exe" if os.name == "nt" else "gfxhpc_cpu"


def compiler_path(env: dict[str, str]) -> Path | None:
    requested = env.get("CXX", "").strip().strip('"')
    found = shutil.which(requested or "g++", path=env.get("PATH"))
    if found:
        return Path(found).absolute()
    if requested:
        raise RuntimeError(f"Sprawdź ścieżkę do kompilatora w CXX. Nie znaleziono {requested}.")
    if os.name == "nt":
        cl = shutil.which("cl.exe", path=env.get("PATH"))
        if cl and env.get("INCLUDE") and env.get("LIB"):
            return Path(cl).absolute()
        for folder in ("C:/msys64/ucrt64/bin", "C:/mingw64/bin", "C:/Strawberry/c/bin"):
            path = Path(folder) / "g++.exe"
            if path.is_file():
                return path
    return None


def compile_direct(compiler: Path, folder: Path, env: dict[str, str], tests: bool) -> tuple[Path, dict]:
    env["PATH"] = str(compiler.parent) + os.pathsep + env.get("PATH", "")
    source = os.path.relpath(ROOT / "native" / "cpu.cpp", folder)
    if compiler.stem.lower() in {"cl", "clang-cl"}:
        args = ["/nologo", "/O2", "/EHsc", "/std:c++17", "/fp:precise", source, "/Fe" + WORKER]
        identify = [str(compiler)]
    else:
        args = ["-O3", "-std=c++17", "-ffp-contract=off", "-pthread", source, "-o", WORKER]
        identify = [str(compiler), "--version"]
    subprocess.run([str(compiler), *args], cwd=folder, env=env, check=True)
    if tests:
        test = folder / ("render_tests.exe" if os.name == "nt" else "render_tests")
        test_src = os.path.relpath(ROOT / "native" / "render" / "tests.cpp", folder)
        test_args = [test_src if arg == source else arg.replace(WORKER, test.name) for arg in args]
        subprocess.run([str(compiler), *test_args], cwd=folder, env=env, check=True)
        subprocess.run([str(test)], cwd=folder, env=env, check=True)
        print("Native render tests OK", flush=True)
    version = subprocess.run(identify, cwd=folder, env=env, capture_output=True)
    description = (version.stdout + version.stderr).decode(errors="replace").strip()
    return folder / WORKER, {"command": [compiler.name, *args], "compiler": description}


def compile_cmake(folder: Path, env: dict[str, str], tests: bool) -> tuple[Path, dict]:
    if not shutil.which("cmake", path=env.get("PATH")):
        raise RuntimeError(
            "Wymagany jest kompilator C++17. Dodaj g++ do PATH, ustaw CXX "
            "lub udostępnij CMake z narzędziami C++."
        )
    configure = ["cmake", "-S", os.path.relpath(ROOT, folder), "-B", "."]
    configure.extend(["-DCMAKE_BUILD_TYPE=Release", "-DBUILD_TESTING=" + ("ON" if tests else "OFF")])
    command = ["cmake", "--build", ".", "--config", "Release", "--target", "gfxhpc_cpu"]
    subprocess.run(configure, cwd=folder, env=env, check=True)
    subprocess.run(command, cwd=folder, env=env, check=True)
    if tests:
        subprocess.run([*command[:-1], "render_tests"], cwd=folder, env=env, check=True)
        subprocess.run(["ctest", "-C", "Release", "--output-on-failure"], cwd=folder, env=env, check=True)
    description = (folder / "compiler.txt").read_text(encoding="utf-8").strip()
    return folder / "bin" / WORKER, {
        "command": command,
        "configure": configure,
        "compiler": description,
    }


def build_worker(env: dict[str, str], *, cmake: bool = False, tests: bool = False) -> None:
    """Stage a fresh build so that a stale CMake cache cannot affect the run."""
    output = BUILD / "bin"
    output.mkdir(parents=True, exist_ok=True)
    compiler = None if cmake else compiler_path(env)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="cpu-") as stage:
        folder = Path(stage)
        if compiler:
            print(f"Kompilacja CPU przy użyciu {compiler}", flush=True)
            worker, info = compile_direct(compiler, folder, env, tests)
        else:
            print("Kompilacja CPU przy użyciu CMake", flush=True)
            worker, info = compile_cmake(folder, env, tests)
        subprocess.run([str(worker), "--list"], cwd=folder, env=env, check=True)
        info.update(target="cpu", arch=None, platform=platform.platform())
        metadata = folder / "gfxhpc_cpu.json"
        metadata.write_text(json.dumps(info, indent=2), encoding="utf-8")
        worker.replace(output / WORKER)
        metadata.replace(output / metadata.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cmake", action="store_true")
    parser.add_argument("--tests", action="store_true")
    args = parser.parse_args()
    build_worker(dict(os.environ), cmake=args.cmake, tests=args.tests)
