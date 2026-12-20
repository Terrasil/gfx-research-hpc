"""HPC 02. Local hardware inventory and an optional AMD HIP computation check."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WINDOWS = os.name == "nt"
SOURCE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "axpy.cpp"


def safe(value):
    text = " ".join(str(value).split())
    if "/" in text or "\\" in text:
        return "[pominięto ścieżkę]"
    return text[:160]


def invoke(command, folder, env, seconds=20):
    try:
        job = subprocess.run(command, cwd=folder, env=env, capture_output=True,
                             stdin=subprocess.DEVNULL, timeout=seconds)
        if job.returncode:
            return f"błąd procesu {job.returncode}", ""
        return "OK", job.stdout.decode("utf-8-sig", "replace").strip()
    except subprocess.TimeoutExpired:
        return f"limit {seconds} s", ""
    except OSError as exc:
        return f"błąd uruchomienia {exc.errno}", ""


def inventory(lines, folder, env):
    lines.append(f"CPU | wątki logiczne w systemie | {os.cpu_count()}")
    if not WINDOWS:
        lines.append("Inwentaryzacja Windows CIM | poza Windows")
        return
    script = """
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$cpu = @(Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors)
$gpu = @(Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion)
@{cpu=$cpu;gpu=$gpu} | ConvertTo-Json -Compress -Depth 4
"""
    ps = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    code, text = invoke([str(ps), "-NoProfile", "-NonInteractive", "-Command", script], folder, env)
    if code != "OK":
        lines.append(f"Windows CIM | {code}")
        return
    data = json.loads(text)
    for cpu in data["cpu"]:
        lines.append("CPU | {} | rdzenie {} | wątki {}".format(
            safe(cpu["Name"]), safe(cpu["NumberOfCores"]), safe(cpu["NumberOfLogicalProcessors"])))
    for gpu in data["gpu"]:
        lines.append("Windows GPU | {} | sterownik {}".format(
            safe(gpu["Name"]), safe(gpu["DriverVersion"])))
    if not data["gpu"]:
        lines.append("Windows GPU | CIM nie zwrócił kart")


def hip_bins():
    roots = [Path(os.environ[k]) / "bin" for k in ("HIP_PATH", "ROCM_PATH") if os.environ.get(k)]
    if WINDOWS:
        amd = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "AMD" / "ROCm"
        roots.extend(sorted(amd.glob("*/bin"), reverse=True))
    else:
        roots.append(Path("/opt/rocm/bin"))
    return roots


def compiler():
    result = shutil.which("hipcc")
    if result:
        return Path(result).resolve()
    for folder in hip_bins():
        for name in (("hipcc.exe", "hipcc.bat") if WINDOWS else ("hipcc",)):
            if (folder / name).is_file():
                return (folder / name).resolve()
    return None


def runtime_probe():
    # Keep driver initialization in a time-limited child process.
    if WINDOWS:
        places = [Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32", *hip_bins()]
        names = [str(dll) for place in places for dll in sorted(place.glob("amdhip64*.dll"), reverse=True)]
    else:
        names = ["libamdhip64.so"]
    for name in names:
        try:
            lib = ctypes.CDLL(name)
            count = ctypes.c_int()
            code = lib.hipGetDeviceCount(ctypes.byref(count))
        except (OSError, AttributeError):
            continue
        if code:
            return {"error": code}
        found = []
        for index in range(count.value):
            model = ctypes.create_string_buffer(256)
            try:
                status = lib.hipDeviceGetName(model, len(model), index)
            except AttributeError:
                status = -1
            found.append(model.value.decode(errors="replace") if not status else "?")
        return {"devices": found}
    return {}


def runtime(lines, folder, env):
    code, text = invoke([sys.executable, "-B", str(Path(__file__).resolve()), "--runtime"], folder, env)
    if code != "OK":
        lines.append(f"HIP runtime | {code}")
        return
    answer = json.loads(text)
    if "error" in answer:
        lines.append(f"HIP runtime | hipGetDeviceCount zwrócił kod {int(answer['error'])}")
    elif "devices" in answer:
        lines.append(f"HIP runtime | liczba urządzeń {len(answer['devices'])}")
        for i, name in enumerate(answer["devices"]):
            lines.append(f"HIP runtime [{i}] | {safe(name)}")
    else:
        lines.append("HIP runtime | nie udało się załadować biblioteki AMD HIP")


def compute(lines, folder, env):
    cc = compiler()
    if not cc:
        lines.append("hipcc | nie wykryto kompilatora")
        lines.append("AXPY | pominięto z powodu braku hipcc")
        return
    env["PATH"] = str(cc.parent) + os.pathsep + env.get("PATH", "")
    env["HIP_PLATFORM"] = "amd"
    code, text = invoke([str(cc), "--version"], folder, env)
    version = re.search(r"(?:HIP version|clang version)\s*:?\s*([0-9.]+)", text, re.I)
    lines.append(f"hipcc | wykryto | wersja {version[1] if version else 'nieznana'} | --version {code}")
    if not SOURCE.is_file():
        lines.append("AXPY | brak tests/fixtures/axpy.cpp w projekcie GFX")
        return
    try:
        from hiphpclib.native import build_command
    except ImportError:
        lines.append("AXPY | nie można zaimportować hiphpclib.native")
        return
    exe = folder / ("axpy.exe" if WINDOWS else "axpy")
    command = build_command(SOURCE, exe, "amd")
    command[0] = str(cc)
    code, _ = invoke(command, folder, env, 100)
    lines.append(f"AXPY | kompilacja HIP AMD | {code}")
    if code != "OK":
        return
    if not exe.is_file():
        lines.append("AXPY | kompilator nie utworzył programu")
        return
    code, text = invoke([str(exe), "--list"], folder, env)
    if code != "OK":
        lines.append(f"AXPY | lista urządzeń | {code}")
        return
    devices = {}
    for line in text.splitlines():
        match = re.fullmatch(r"(\d+) (.+) PCI ([0-9a-fA-F:.]+)", line.strip())
        if match:
            devices[int(match[1])] = safe(match[2]) + " PCI " + match[3]
    if not devices:
        lines.append("AXPY | brak rozpoznanych urządzeń HIP w wyniku --list")
    for idx, device in devices.items():
        code, result = invoke([str(exe), str(idx)], folder, env, 30)
        passed = code == "OK" and "Verified 131071 AXPY elements" in result.splitlines()
        status = "OK, sprawdzono 131071 elementów" if passed else (
            code if code != "OK" else "nie potwierdzono poprawności wyniku")
        lines.append(f"AXPY HIP [{idx}] | {device} | {status}")


def diagnose(output: Path) -> str:
    """Save a new text report. Allow an inventory even when HIP is unavailable."""
    if output.suffix.lower() != ".txt":
        raise ValueError("Use a .txt file for the hardware report")
    if output.exists():
        raise FileExistsError("Choose a new report file")
    output.parent.mkdir(exist_ok=True, parents=True)
    lines = [
        "HPC 02 | Diagnostyka urządzeń",
        f"System | {safe(platform.system())} {safe(platform.release())}",
        f"Python | {platform.python_version()} | {64 if sys.maxsize > 2**32 else 32} bit",
        "Wykrycie urządzenia przez system lub HIP nie potwierdza wykonania obliczeń.",
        "AXPY sprawdza poprawność prostego obliczenia. Nie mierzy wydajności renderera.",
    ]
    with tempfile.TemporaryDirectory(
        dir=output.parent, prefix="diag-", ignore_cleanup_errors=True
    ) as temp:
        env = dict(
            os.environ, TEMP=temp, TMP=temp, TMPDIR=temp, PYTHONDONTWRITEBYTECODE="1",
            PYTHONUTF8="1", AMD_COMGR_CACHE="0", HIP_CACHE_PATH=temp,
        )
        for step in (inventory, runtime, compute):
            print(f"HPC 02 | {step.__name__}", flush=True)
            try:
                step(lines, Path(temp), env)
            except Exception as exc:
                # A missing driver or malformed reply must not suppress the other probes.
                # Omit exception text and stderr since they can contain local paths.
                lines.append(f"{step.__name__} | {type(exc).__name__}")
    report = "\n".join(lines) + "\n"
    with output.open("x", encoding="utf-8") as stream:
        stream.write(report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--out", type=Path, required=True, help="New .txt report file")
    args = parser.parse_args()
    output = args.out.absolute()
    try:
        report = diagnose(output)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(report)
    print("Zapisano raport diagnostyczny")
    print(output)


if __name__ == "__main__":
    if sys.argv[1:] == ["--runtime"]:
        print(json.dumps(runtime_probe()))
    else:
        main()
