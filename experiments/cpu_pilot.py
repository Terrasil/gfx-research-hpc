"""Offline CPU research protocol and independent audit of the saved linear images."""

from __future__ import annotations

import csv
import hashlib
import itertools
import json
import math
from pathlib import Path

from experiments import stop_probe
from experiments.catalog import select
from experiments.progressive import merge
from gfxhpc.images import rmse
from gfxhpc.records import write_json

VIEWS = stop_probe.DEFAULT
REPEATS = 3
REFERENCE_SPP = 256
RESULT_FILES = ("manifest.json", "summary.csv", "paired.csv", "raw.csv", "PODSUMOWANIE.txt")


def thread_count(available: int | None) -> int:
    return min(8, available or 1)


def check_models() -> None:
    select(tuple(dict.fromkeys(stop_probe.VIEWS[view][0] for view in VIEWS)))


def probe_arguments(folder: Path, threads: int) -> list[str]:
    return [
        "experiments.stop_probe", "--backend", "cpu", "--views", *VIEWS,
        "--out", str(folder), "--threads", str(threads), "--repeats", str(REPEATS),
        "--ref-spp", str(REFERENCE_SPP), "--save-linear",
    ]


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _require(value: bool, reason: str) -> None:
    if not value:
        raise ValueError(reason)


def _audit_images(folder: Path, meta: dict) -> int:
    refs = {}
    for view in VIEWS:
        images = [
            (folder / "linear" / view / f"ref-{s}.rgb32f").read_bytes()
            for s in stop_probe.REFS
        ]
        _require(
            [hashlib.sha256(i).hexdigest() for i in images] == meta["views"][view]["reference_sha256"],
            "Niezgodne obrazy odniesienia.",
        )
        refs[view] = merge(*images, 1, 1)
    expected = set(itertools.product(
        VIEWS, stop_probe.SEEDS, stop_probe.METHODS, range(1, REPEATS + 1)
    ))
    raw = _read(folder / "raw.csv")
    digests = {}
    for row in raw:
        view, seed = row["view"], int(row["seed"])
        method, repeat = row["method"], int(row["repeat"])
        key = view, seed, method
        trial = *key, repeat
        _require(trial in expected, "Powtórzony lub nieoczekiwany pomiar.")
        expected.remove(trial)
        ms = float(row["ms"])
        _require(math.isfinite(ms) and ms > 0, "Nieprawidłowy czas.")
        digest = digests.setdefault(key, row["sha256"])
        _require(digest == row["sha256"], "Niezgodne powtórzenia.")
        if repeat != 1:
            continue
        path = folder / "linear" / view / f"{seed}-{method}.rgb32f"
        data = path.read_bytes()
        _require(hashlib.sha256(data).hexdigest() == digest, "Niezgodny skrót wyniku.")
        err = rmse(data, refs[view])
        _require(
            abs(err - float(row["rmse"])) < 1e-10
            and row["passed"] == str(err <= stop_probe.LIMIT),
            "Niezgodny wynik audytu.",
        )
        if not method.startswith("fixed-"):
            fixed = path.with_name(f"{seed}-fixed-{int(row['spp'])}.rgb32f").read_bytes()
            _require(rmse(data, fixed) < 2e-6, "Niespójne próbki.")
    _require(not expected, "Brak części pomiarów.")
    paired = _read(folder / "paired.csv")
    keys = {(r["view"], int(r["seed"]), r["method"]) for r in paired}
    _require(len(keys) == len(paired) and keys == digests.keys(), "Niepełne pary.")
    return len(raw)


def verify(
    folder: Path, *, launcher_sha256: str | None = None, build_script_sha256: str | None = None
) -> str:
    """Check trial completeness and image fidelity before writing the pilot report."""
    meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    _require(meta["status"] == "complete" and tuple(meta["views"]) == VIEWS, "Brakuje ujęć.")
    _require(
        tuple(meta["seeds"]) == stop_probe.SEEDS
        and tuple(meta["methods"]) == stop_probe.METHODS
        and tuple(meta["refs"]) == stop_probe.REFS
        and meta["limit"] == stop_probe.LIMIT
        and meta["repeats"] == REPEATS,
        "Nieprawidłowy zestaw prób.",
    )
    count = _audit_images(folder, meta)
    rows = [r for r in _read(folder / "summary.csv") if r["view"] == "all"]
    _require(
        len(rows) == len(stop_probe.METHODS)
        and {r["method"] for r in rows} == set(stop_probe.METHODS),
        "Niepełne zestawienie.",
    )
    lines = [
        f"Test CPU ukończony. Liczba pomiarów {count}",
        "Kolejne powtórzenia tego samego ziarna służą wyłącznie do pomiaru czasu.",
        "Przekroczenie limitu błędu obrazu jest wynikiem badania.",
        "Metoda           Zaliczenia      Średni czas [ms]",
    ]
    for row in rows:
        lines.append(
            f"{row['method']:<16} {row['passed']:>2}/{row['cases']:<3}"
            f"          {float(row['mean_ms']):9.2f}"
        )
    report = "\n".join(lines)
    (folder / "PODSUMOWANIE.txt").write_text(report + "\n", encoding="utf-8")
    meta["pilot_id"] = "HPC-01-CPU"
    meta["seed_usage"] = {"control": stop_probe.SEEDS[:1], "additional": stop_probe.SEEDS[1:]}
    meta["code"]["experiments/cpu_pilot.py"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if launcher_sha256:
        meta["launcher_sha256"] = launcher_sha256
    if build_script_sha256:
        meta["build_script_sha256"] = build_script_sha256
    for worker in meta["worker"].values():
        build = worker.get("build") or {}
        if build.get("compiler"):
            build["compiler"] = build["compiler"].splitlines()[0]
    write_json(folder / "manifest.json", meta)
    return report
