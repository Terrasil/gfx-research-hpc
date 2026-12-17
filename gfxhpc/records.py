"""Provenance and raw records. Refuse to mix incompatible experiments."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from .build import ROOT, binary
from .config import Experiment
from .execution import Execution
from .workers import Pool


def write_json(path: Path, data: dict) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8")


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def fingerprint(value: dict) -> str:
    payload = json.dumps(value, sort_keys=True, allow_nan=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def machine() -> dict:
    cpu = platform.processor()
    if sys.platform == "linux":
        info = Path("/proc/cpuinfo")
        if info.is_file():
            for line in info.read_text(encoding="utf-8").splitlines():
                if line.startswith("model name"):
                    cpu = line.partition(":")[2].strip()
                    break
    return {
        "os": platform.platform(),
        "machine": platform.machine(),
        "cpu": cpu,
        "logical_cpus": os.cpu_count(),
        "python": platform.python_version(),
        "affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
    }


def worker_metadata(pool: Pool) -> dict:
    workers = {}
    for key, worker in pool.workers.items():
        path = binary(worker.device.backend)
        build_info = path.with_suffix(".json")
        workers[key] = {
            "description": worker.description,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "build": json.loads(build_info.read_text(encoding="utf-8"))
            if build_info.exists()
            else None,
        }
    return workers


def source_hashes() -> dict:
    files = [
        path
        for directory in ("gfxhpc", "native")
        for path in (ROOT / directory).rglob("*")
        if path.suffix in {".py", ".cpp", ".hpp", ".cu"}
    ]
    files.extend([ROOT / "CMakeLists.txt", ROOT / "run.py", ROOT / "study.py"])
    code = {
        path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(files)
    }
    import hiphpclib

    core = Path(hiphpclib.__file__).parent
    for path in sorted(core.rglob("*")):
        if path.suffix in {".hpp", ".py"}:
            key = "hiphpclib/" + path.relative_to(core).as_posix()
            code[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    return code


def manifest(config: Experiment, pool: Execution) -> dict:
    system = machine()
    meters = pool.meter_info
    workers = pool.inventory
    hashes = source_hashes()
    settings = asdict(config)
    scene = settings["workload"]["scene"]
    if isinstance(scene, dict):
        # Record the geometry fingerprint without embedding the mesh in every report.
        del scene["payload"]
        if scene.get("mesh"):
            scene["mesh"].pop("location")
    conditions = {
        "system": system,
        "workers": workers,
        "cluster": pool.cluster,
        "workload": dict(settings["workload"]),
        "measurement": settings["measurement"],
        "plans": settings["plans"],
        "objectives": config.search.objectives,
        "max_rmse": config.search.max_rmse,
        "meters": meters,
        "code": hashes,
    }
    conditions["workload"]["scene"] = config.workload.scene_key
    comparison_key = fingerprint(conditions)
    conditions["workload"].pop("scene")
    return {
        "schema": 2,
        "utc_start": datetime.now(UTC).isoformat(),
        "comparison_key": comparison_key,
        "transfer_key": fingerprint(conditions),
        "system": system,
        "workers": workers,
        "cluster": pool.cluster,
        "code_sha256": hashes,
        "meters": meters,
        "settings": settings,
    }
