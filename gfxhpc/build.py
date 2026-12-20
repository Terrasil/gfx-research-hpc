"""Compile one isolated executable per backend, keeping the CPU build independent."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

from hiphpclib.native import BACKENDS as BACKENDS
from hiphpclib.native import compile_backend

ROOT = Path(__file__).resolve().parents[1]
BUILD = Path(os.environ.get("GFXHPC_BUILD_DIR", ROOT / "build")).resolve()
BIN = BUILD / "bin"


def binary(backend: str) -> Path:
    suffix = ".exe" if os.name == "nt" else ""
    return BIN / f"gfxhpc_{backend}{suffix}"


def compile_worker(target: str, arch: str | None = None) -> None:
    BIN.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    if target == "cpu":
        if arch:
            raise ValueError("--arch applies to GPU builds only")
        if shutil.which("cmake"):
            configure = ["cmake", "-S", ".", "-B", str(BUILD), "-DCMAKE_BUILD_TYPE=Release"]
            subprocess.run(configure, cwd=ROOT, check=True)
            command = ["cmake", "--build", str(BUILD), "--config", "Release", "--parallel"]
            subprocess.run(command, cwd=ROOT, env=env, check=True)
        else:
            command = compile_backend(ROOT / "native/cpu.cpp", binary(target), target)
    else:
        command = compile_backend(ROOT / "native/gpu.cu", binary(target), target, arch)
    metadata = {
        "command": command,
        "platform": platform.platform(),
        "target": target,
        "arch": arch,
    }
    cache = BUILD / "CMakeCache.txt"
    if target == "cpu" and command[0] == "cmake":
        info = BUILD / "compiler.txt"
        metadata["compiler"] = info.read_text(encoding="utf-8").strip()
        metadata["cmake"] = [
            line
            for line in cache.read_text(encoding="utf-8").splitlines()
            if line.startswith(
                ("CMAKE_CXX_COMPILER:", "CMAKE_CXX_FLAGS:", "CMAKE_CXX_FLAGS_RELEASE:")
            )
        ]
    else:
        version = subprocess.run(
            [command[0], "--version"], env=env, capture_output=True, check=False
        )
        metadata["compiler"] = version.stdout.decode(errors="replace").strip()
    binary(target).with_suffix(".json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(f"Built {binary(target)}")
