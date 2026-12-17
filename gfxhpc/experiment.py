"""Measure identical image jobs in randomized blocks and audit each decision."""

from __future__ import annotations

import csv
import hashlib
import json
import random
import time
from pathlib import Path
from statistics import median

from .config import Candidate, Device, Experiment, Plan, Workload
from .execution import Execution, Session, pool_for
from .images import preview, rmse, select_rows
from .records import manifest, write_csv, write_json
from .report import write_report
from .search import mark_pareto, pilot_positions, shortlist, summarize

TRIAL_FIELDS = (
    "phase",
    "round",
    "id",
    "plan",
    "samples",
    "depth",
    "rows",
    "batch",
    "time_ms",
    "energy_j",
    "prepare_ms",
    "batch_ms",
    "batch_j",
    "collect_ms",
    "remote_bytes",
    "worker_batch_ms",
    "domain_batch_j",
    "row_counts",
    "rmse",
    "sha256",
)


def reference_job(work: Workload) -> Candidate:
    cpu = Device("cpu", 0, work.reference_threads, 1)
    return Candidate("reference", work.reference_samples, work.reference_depth, Plan("CPU", (cpu,)))


def _reference(pool: Execution, work: Workload, directory: Path, metadata: dict) -> bytes:
    print(f"Reference: {work.reference_samples} spp, CPU", flush=True)
    start = time.perf_counter()
    pool.prepare(work, reference_job(work), list(range(work.height)), work.reference_seed)
    prepare_ms = (time.perf_counter() - start) * 1000
    timing = pool.render(1)
    image = pool.image()
    metadata["reference"] = {
        "prepare_ms": prepare_ms,
        "render_ms": timing.batch_ms,
        "sha256": hashlib.sha256(image).hexdigest(),
    }
    preview(directory / "reference.png", work.width, work.height, image)
    (directory / "reference.rgb32f").write_bytes(image)
    metadata["reference"]["total_s"] = time.perf_counter() - start
    return image


def _prior_ids(prior: Path, metadata: dict, config: Experiment) -> list[str]:
    path = prior / "summary.json"
    raw = path.read_bytes()
    source = json.loads(raw)
    if source.get("strategy") != "grid" or source.get("transfer_key") != metadata["transfer_key"]:
        raise ValueError("Transfer needs a compatible grid from another scene")
    if source.get("scene_key", source["scene"]) == config.workload.scene_key:
        raise ValueError("Use a different scene to avoid leaking target results")
    expected = {item.id: (item.samples, item.depth, item.plan.name) for item in config.candidates()}
    actual = {row["id"]: (row["samples"], row["depth"], row["plan"]) for row in source["rows"]}
    if expected != actual or len(actual) != len(source["rows"]):
        raise ValueError("Prior grid is incomplete or has different candidates")
    metadata["prior"] = {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "scene": source["scene"],
        "prior_search_time_s": source["search_time_s"],
        "prior_measured_energy_j": source["measured_energy_j"],
    }
    return shortlist(source["rows"], config.search)


class SearchRun:
    def __init__(
        self, config: Experiment, directory: Path, pool: Execution, writer: csv.DictWriter
    ):
        self.config = config
        self.directory = directory
        self.pool = pool
        self.writer = writer
        self.measured_time_s = 0.0
        self.measured_energy_j = 0.0
        self.export_time_s = 0.0

    def _trial(self, candidate: Candidate, rows: list[int], phase: str, repeat: int) -> dict:
        work = self.config.workload
        measurement = self.config.measurement
        preparation = time.perf_counter_ns()
        self.pool.prepare(work, candidate, rows, work.seed)
        prepare_ms = (time.perf_counter_ns() - preparation) / 1e6
        if measurement.warmup:
            self.pool.render(measurement.warmup)
        batch = measurement.batch
        timing = self.pool.render(batch, measured=True)
        self.measured_time_s += timing.batch_ms / 1000
        energy = None
        if timing.domains_j:
            energy = sum(timing.domains_j.values())
            self.measured_energy_j += energy
        counts = self.pool.row_counts
        return {
            "phase": phase,
            "round": repeat + 1,
            "id": candidate.id,
            "plan": candidate.plan.name,
            "samples": candidate.samples,
            "depth": candidate.depth,
            "rows": len(rows),
            "batch": batch,
            "time_ms": timing.batch_ms / batch,
            "energy_j": energy / batch if energy is not None else None,
            "prepare_ms": prepare_ms,
            "batch_ms": timing.batch_ms,
            "collect_ms": timing.collect_ms / batch if timing.collect_ms is not None else None,
            "remote_bytes": timing.remote_bytes if self.pool.cluster else None,
            "batch_j": energy,
            "worker_batch_ms": json.dumps(timing.worker_ms),
            "domain_batch_j": json.dumps(timing.domains_j),
            "row_counts": json.dumps(counts),
        }

    def _save_image(self, name: str, image: bytes | bytearray) -> None:
        start = time.perf_counter()
        work = self.config.workload
        path = self.directory / "images" / name
        preview(path.with_suffix(".png"), work.width, work.height, image)
        if self.config.measurement.save_linear:
            path.with_suffix(".rgb32f").write_bytes(image)
        self.export_time_s += time.perf_counter() - start

    def evaluate(
        self,
        candidates: list[Candidate],
        phase: str,
        rows: list[int],
        reference: bytes,
        repeats: int,
    ) -> list[dict]:
        trials = {item.id: [] for item in candidates}
        order = candidates.copy()
        rng = random.Random(self.config.search.order_seed + int(phase == "full"))
        for repeat in range(repeats):
            rng.shuffle(order)
            print(f"{phase}: round {repeat + 1}/{repeats}, {len(order)} configurations", flush=True)
            for item in order:
                trial = self._trial(item, rows, phase, repeat)
                if repeat == 0:
                    image = self.pool.image()
                    trial["rmse"] = rmse(image, reference)
                    trial["sha256"] = hashlib.sha256(image).hexdigest()
                    if phase == "full":
                        self._save_image(item.id, image)
                elif repeat == repeats - 1:
                    digest = hashlib.sha256(self.pool.image()).hexdigest()
                    if digest != trials[item.id][0]["sha256"]:
                        raise RuntimeError(f"Non-reproducible image: {phase} {item.id}")
                    trial["sha256"] = digest
                trials[item.id].append(trial)
                self.writer.writerow(trial)

        records = [
            summarize(
                item, trials[item.id], trials[item.id][0]["rmse"], self.config.search.max_rmse
            )
            for item in candidates
        ]
        for row in records:
            observations = trials[row["id"]]
            row["sha256"] = observations[0]["sha256"]
            if self.pool.cluster:
                row["collect_ms"] = median(trial["collect_ms"] for trial in observations)
                row["remote_bytes"] = observations[0]["remote_bytes"]
            if phase == "pilot":
                row["preview"] = ""
        mark_pareto(records, self.config.search.objectives)
        return records

    def select(self, reference: bytes, metadata: dict, prior: Path | None) -> list[Candidate]:
        options = self.config.search
        work = self.config.workload
        items = self.config.candidates()
        if options.strategy == "grid":
            return items
        if options.strategy == "random":
            return random.Random(options.order_seed).sample(items, options.keep)
        if options.strategy == "transfer":
            if prior is None:
                raise ValueError("Transfer requires --prior DIRECTORY")
            selected = _prior_ids(prior, metadata, self.config)
        else:
            rows = pilot_positions(work.height, options.pilot_rows, options.order_seed)
            metadata["pilot_rows"] = rows
            target = select_rows(reference, work.width, rows)
            records = self.evaluate(items, "pilot", rows, target, options.pilot_repeats)
            write_csv(self.directory / "pilot.csv", records)
            selected = shortlist(records, options)
        return [item for item in items if item.id in selected]


def run(
    config: Experiment,
    directory: Path,
    prior: Path | None = None,
    *,
    session: Session | None = None,
) -> dict:
    search = config.search
    if (search.strategy == "transfer") != (prior is not None):
        raise ValueError("Only transfer uses --prior, and requires a prior grid directory")
    if directory.exists():
        raise FileExistsError(f"Output directory already exists: {directory}")
    work = config.workload
    measure = config.measurement
    with pool_for(config, session) as pool:
        pool.open((reference_job(work).plan, *config.plans), measure.sources)
        directory.mkdir(parents=True)
        (directory / "images").mkdir()
        metadata = manifest(config, pool)
        metadata["status"] = "incomplete"
        write_json(directory / "manifest.json", metadata)
        reference = _reference(pool, work, directory, metadata)
        with (directory / "trials.csv").open("w", newline="", encoding="utf-8", buffering=1) as log:
            writer = csv.DictWriter(log, fieldnames=TRIAL_FIELDS)
            writer.writeheader()
            experiment = SearchRun(config, directory, pool, writer)
            start = time.perf_counter()
            selected = experiment.select(reference, metadata, prior)
            metadata["selected"] = [item.id for item in selected]
            full = experiment.evaluate(
                selected, "full", list(range(work.height)), reference, measure.repeats
            )
            elapsed = time.perf_counter() - start

    summary = {
        "experiment": config.name,
        "cluster": metadata["cluster"],
        "comparison_key": metadata["comparison_key"],
        "transfer_key": metadata["transfer_key"],
        "algorithm": work.algorithm,
        "scene": work.scene_name,
        "scene_key": work.scene_key,
        "width": work.width,
        "height": work.height,
        "reference": "reference.png",
        "reference_time_s": metadata["reference"]["total_s"],
        "max_rmse": search.max_rmse,
        "objectives": list(search.objectives),
        "strategy": search.strategy,
        "sources": list(measure.sources),
        "repeats": measure.repeats,
        "batch": measure.batch,
        "search_time_s": elapsed - experiment.export_time_s,
        "image_export_time_s": experiment.export_time_s,
        "measured_time_s": experiment.measured_time_s,
        "measured_energy_j": experiment.measured_energy_j if measure.sources else None,
        "rows": full,
    }
    write_csv(directory / "summary.csv", full)
    write_report(directory, summary)
    metadata["status"] = "complete"
    write_json(directory / "manifest.json", metadata)
    write_json(directory / "summary.json", summary)
    return summary
