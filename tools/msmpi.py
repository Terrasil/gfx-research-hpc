"""Optional Windows x64 build for the MPI studies using MSVC and the MS-MPI SDK."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

WINDOWS = os.name == "nt"


def _sdk(env):
    root = Path(env.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Microsoft SDKs" / "MPI"
    headers = Path(env.get("MSMPI_INC", str(root / "Include")).strip('"'))
    library = Path(env.get("MSMPI_LIB64", str(root / "Lib" / "x64")).strip('"')) / "msmpi.lib"
    if not (headers / "mpi.h").is_file() or not library.is_file():
        raise FileNotFoundError("Brak MS-MPI SDK x64. Sprawdź MSMPI_INC i MSMPI_LIB64.")
    return headers.resolve(), library.resolve()


def _compiler(env):
    compiler = shutil.which("cl.exe", path=env.get("PATH", ""))
    if compiler and env.get("INCLUDE") and env.get("LIB") and env.get(
        "VSCMD_ARG_TGT_ARCH", "x64"
    ).lower() in {"x64", "amd64"}:
        return compiler
    base = Path(env.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
    locator = base / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not locator.is_file():
        raise FileNotFoundError("Uruchom x64 Native Tools Command Prompt for VS lub zainstaluj MSVC.")
    install = subprocess.run(
        [str(locator), "-latest", "-products", "*", "-requires",
         "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath", "-utf8"],
        env=env, capture_output=True, check=True, timeout=15,
    ).stdout.decode("utf-8-sig").strip()
    setup = Path(install) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
    if not install or not setup.is_file():
        raise FileNotFoundError("Brak instalacji Visual Studio z vcvars64.bat.")
    # Keep paths out of the command string. Only the child shell runs the setup script.
    cmd = Path(env.get("SYSTEMROOT", "C:/Windows")) / "System32" / "cmd.exe"
    result = subprocess.run(
        [str(cmd), "/d", "/u", "/v:off", "/c", "call vcvars64.bat >nul && set"],
        cwd=setup.parent, env=env, capture_output=True, check=True, timeout=45,
    )
    for line in result.stdout.decode("utf-16-le").splitlines():
        key, sep, value = line.partition("=")
        if key and sep:
            env[key.upper()] = value
    compiler = shutil.which("cl.exe", path=env.get("PATH", ""))
    if not compiler or not env.get("INCLUDE") or not env.get("LIB"):
        raise FileNotFoundError("Nie można przygotować MSVC x64.")
    return compiler


def _build(source, binary, include, standard, env, *, quiet=False):
    if not WINDOWS:
        raise OSError("MS-MPI SDK wymaga systemu Windows.")
    if standard not in (17, 20):
        raise ValueError("Expected C++17 or C++20")
    child = {key.upper(): value for key, value in env.items()}
    headers, library = _sdk(child)
    compiler = _compiler(child)
    binary = binary.absolute()
    args = [compiler, "/nologo", "/O2", "/EHsc", f"/std:c++{standard}", "/utf-8",
            "/DNOMINMAX", "/fp:precise", "/I" + str(headers)]
    if include is not None:
        args.append("/I" + str(include.resolve()))
    args.extend([str(source.resolve()), "/Fe" + str(binary), str(library), "/link",
                 "/MACHINE:X64", "/STACK:8388608"])
    subprocess.run(args, cwd=binary.parent, env=child, check=True, capture_output=quiet,
                   stdin=subprocess.DEVNULL, timeout=60 if quiet else 180)
    if not binary.is_file():
        raise FileNotFoundError(f"MSVC nie utworzył pliku {binary}")


def available(env: dict) -> bool:
    """Check compile and link without starting MPI ranks or changing the caller's environment."""
    if not WINDOWS:
        return False
    try:
        with tempfile.TemporaryDirectory(prefix="gfx-msmpi-") as work:
            source = Path(work) / "probe.cpp"
            source.write_text(
                "#include <mpi.h>\nint main(int argc, char **argv) {"
                " MPI_Init(&argc, &argv); return MPI_Finalize(); }\n", encoding="ascii",
            )
            _build(source, Path(work) / "probe.exe", None, 17, env, quiet=True)
            return True
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return False


def build(source: Path, binary: Path, *, include: Path | None = None, standard: int = 17) -> None:
    """Compile and link one study in its temporary build directory."""
    _build(source, binary, include, standard, os.environ)
