"""One independent measurement directory and an auditable record of completed stages."""
from __future__ import annotations

import json
from pathlib import Path
import traceback
from zipfile import ZIP_DEFLATED, ZipFile


def requirements(stage, missing, env):
    """Report only dependencies of the current stage. MPI C++ is separate from mpi4py."""
    import shutil

    needed = {
        "mpi": ("launcher", "python", "numpy"),
        "visibility-mpi": ("launcher", "compiler"),
        "historical-mpi": ("launcher", "compiler"),
        "historical": ("launcher", "compiler"),
        "sampling": ("numpy",),
        "shadows": ("launcher", "compiler", "numpy", "shapely"),
    }.get(stage, ())
    if stage == "shadows" and not env.get("MPICXX") and shutil.which("cmake", path=env.get("PATH")):
        # ShadowPilot can find a native MPI SDK via CMake without a wrapper.
        needed = tuple(name for name in needed if name != "compiler")
    return " ".join(missing[k] for k in needed if k in missing)


class Batch:
    """Never include outputs from an earlier run in the current result."""

    def __init__(self, base: Path, stamp: str, plan):
        self.stamp = stamp
        self.root = base / ("ALL-" + stamp)
        self.root.mkdir(parents=True, exist_ok=False)
        self.rows = {stage: {"status": "PENDING", "reason": ""} for stage in plan}
        self.record()

    def record(self, stage=None, status=None, reason=""):
        if stage is not None:
            self.rows[stage] = {"status": status, "reason": reason}
        target = self.root / "status.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps({"session": self.stamp, "stages": self.rows},
                                  indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(target)

    def finish(self, note):
        statuses = {row["status"] for row in self.rows.values()}
        failed = bool(statuses - {"OK", "SKIPPED"})
        partial = "SKIPPED" in statuses
        label, name = (("BŁĄD", "BLAD") if failed else
                       ("CZĘŚCIOWY", "CZESCIOWY") if partial else ("KOMPLETNY", "KOMPLETNY"))
        rows = [f"Zestaw {self.stamp} | {label}"]
        for stage, item in self.rows.items():
            rows.append(f"{stage:<20} {item['status']:<9} {item['reason']}".rstrip())
        rows.append("HPC-02 oznacza ukończenie diagnostyki. Wynik obliczeń GPU sprawdź w raporcie URZADZENIA.")
        report = "\n".join(rows) + "\n"
        (self.root / "PODSUMOWANIE.txt").write_text(report, encoding="utf-8")
        note(report)
        # Keep the full linear images, raw arrays and local paths in the session directory.
        # The portable ZIP contains the tables and metadata, not copies of other ZIPs.
        path = self.root.parent / f"ZBIORCZE-{name}-{self.stamp}.zip"
        tmp = path.with_suffix(".zip.part")
        with ZipFile(tmp, "x", compression=ZIP_DEFLATED) as z:
            for file in sorted(self.root.rglob("*")):
                if (file.is_file() and not file.is_symlink() and
                        file.suffix.lower() in {".json", ".csv", ".txt"} and not file.name.startswith("LOG-")):
                    z.write(file, file.relative_to(self.root).as_posix())
        with ZipFile(tmp) as z:
            if z.testzip() is not None:
                raise ValueError(f"Błąd kontroli archiwum {tmp}")
        tmp.rename(path)
        note(f"Archiwum zbiorcze    {path}")
        return 1 if failed else 3 if partial else 0


def run_batch(batch, missing, env, execute, note, log):
    """Missing MPI never prevents independent CPU experiments from running."""
    for stage in batch.rows:
        reason = requirements(stage, missing, env)
        if stage == "historical-mpi" and batch.rows["historical-local"]["status"] != "OK":
            reason = "Brak zweryfikowanych danych lokalnych."
        if reason:
            batch.record(stage, "SKIPPED", reason)
            note(f"[{stage}] POMINIĘTO. {reason}")
            continue
        batch.record(stage, "RUNNING")
        try:
            execute(stage)
        except Exception as exc:
            traceback.print_exc(file=log)
            batch.record(stage, "FAILED", str(exc))
            note(f"[{stage}] BŁĄD. {exc}")
            if stage == "tests":
                break
        else:
            batch.record(stage, "OK")
    return batch.finish(note)
