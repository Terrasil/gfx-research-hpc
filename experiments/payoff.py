"""Measure reference-free sample selection and the cost of retaining pilot work."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from gfxhpc.energy import create_meter
from hiphpclib.mpi import launch

from gfxhpc.config import (
    SCENES,
    Candidate,
    Cluster,
    Frame,
    Plan,
    RenderConfig,
    load_config,
    split_sources,
)
from gfxhpc.execution import Execution, check_launch, pool_for
from gfxhpc.images import preview, rmse
from gfxhpc.records import machine, source_hashes, write_csv, write_json
from gfxhpc.rendering import _validate_plan, uniform_plan

from .catalog import BY_NAME, load_view
from .live import WindowSession
from .payoff_config import AUDIT_SEEDS, WARMUP_SEED, Study, arguments
from .payoff_report import write_report
from .payoff_stats import summarize
from .progressive import execute, merge


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def resources(args: argparse.Namespace, session: WindowSession | None):
    size = session.size if session else 1
    if args.device_config:
        config = load_config(args.device_config)
        matches = [plan for plan in config.plans if plan.name == args.plan]
        if len(matches) != 1:
            raise ValueError(f"Expected a single plan named {args.plan!r}")
        setup = RenderConfig(config.cluster, matches[0])
        sources = config.measurement.sources
    else:
        plan = uniform_plan(
            size, args.backend, threads=args.threads, index=args.index, block=args.block
        )
        setup = RenderConfig(Cluster(size), plan)
        sources = tuple(args.energy_source)
    check_launch(setup, session)
    _validate_plan(setup.plan, size)
    if args.require_energy and not sources:
        raise ValueError("This run requires explicit energy counters")
    if session:
        session.check_hosts(setup, bool(sources))
    return setup, split_sources(size, sources)


class EnergyWindow:
    """One cumulative measurement per host, enclosing the entire timed policy."""

    def __init__(self, session: WindowSession | None, groups: dict[int, list[str]]):
        self.session = session
        self.groups = groups
        self.active = bool(groups[0])
        self.meter = create_meter(groups[0]) if not session else None

    def begin(self) -> None:
        if not self.active:
            return
        if self.session:
            self.session.request("begin_window", self.groups)
        else:
            self.meter.start()

    def end(self) -> dict[str, float]:
        if not self.active:
            return {}
        if self.session:
            windows = self.session.request("end_window")
            return {
                f"r{rank}/{source}": joules
                for rank, window in enumerate(windows)
                for source, joules in window["domains_j"].items()
            }
        return self.meter.stop()


@dataclass
class Renderer:
    pool: Execution
    frame: Frame
    plan: Plan
    rows: list[int]

    def render(self, seed: int, offset: int, count: int, depth: int) -> bytes:
        job = Candidate("segment", count, depth, self.plan, sample_offset=offset)
        self.pool.prepare(self.frame, job, self.rows, seed)
        self.pool.render(1)
        return bytes(self.pool.image())


@dataclass(frozen=True)
class Audit:
    image: bytes
    noise: float
    records: list[dict]


def reference(renderer: Renderer, study: Study, output: Path | None) -> Audit:
    images = []
    records = []
    for seed in AUDIT_SEEDS:
        start = time.perf_counter_ns()
        pixels = renderer.render(seed, 0, study.audit_spp, study.audit_depth)
        elapsed = (time.perf_counter_ns() - start) / 1e6
        records.append({"seed": seed, "time_ms": elapsed, "sha256": digest(pixels)})
        images.append(pixels)
        if output:
            (output / f"reference-{seed}.rgb32f").write_bytes(pixels)
    a, b = images
    return Audit(merge(a, b, 1, 1), rmse(a, b) * 0.5, records)


def measure(
    renderer: Renderer, study: Study, energy: EnergyWindow, method: str, seed: int
) -> tuple[bytes, dict]:
    segments = []

    def draw(offset: int, count: int) -> bytes:
        segments.append((offset, count))
        return renderer.render(seed, offset, count, study.depth)

    energy.begin()
    try:
        start = time.perf_counter_ns()
        result = execute(method, draw, study.pilot_spp, study.max_spp, study.limit)
        elapsed = (time.perf_counter_ns() - start) / 1e6
    finally:
        domains = energy.end()

    expected = result.spp + (study.pilot_spp if method == "restart" else 0)
    consumed = sum(n for _, n in segments)
    if consumed != expected:
        raise RuntimeError(f"Invalid work accounting for {method}")
    prediction = result.prediction
    return result.image, {
        "method": method,
        "spp": result.spp,
        "computed_spp": consumed,
        "segments": json.dumps(segments),
        "time_ms": elapsed,
        "selection_ms": result.selection_ms,
        "energy_j": sum(domains.values()) if domains else None,
        "domains_j": json.dumps(domains, sort_keys=True),
        "pilot_error": result.pilot_error,
        "predicted_error": prediction,
        "predicted_pass": None if prediction is None else prediction <= study.limit,
        "sha256": digest(result.image),
    }


def run_block(
    renderer: Renderer,
    study: Study,
    view: str,
    seed: int,
    energy: EnergyWindow,
    audit: Audit,
    out: Path,
    linear: Path | None,
) -> list[dict]:
    # Repeats time the same stream. Only a new seed counts as a new quality case.
    scores = {}
    trials = []
    for iteration in range(1, study.repeats + 1):
        order = list(study.methods)
        random.Random(f"{study.order_seed}/{view}/{seed}/{iteration}").shuffle(order)
        for position, method in enumerate(order, 1):
            image, metrics = measure(renderer, study, energy, method, seed)
            if iteration == 1:
                error = rmse(image, audit.image)
                scores[method] = (metrics["sha256"], error)
                if method == "reuse" and seed == study.seeds[0]:
                    preview(out / "previews" / f"{view}.png", study.width, study.height, image)
                if linear:
                    (linear / f"{seed}-{method}.rgb32f").write_bytes(image)
            output_hash, error = scores[method]
            if metrics["sha256"] != output_hash:
                raise RuntimeError(f"Unstable output for {view}, seed {seed}, {method}")
            trials.append({
                "view": view,
                "seed": seed,
                "repeat": iteration,
                "position": position,
                **metrics,
                "reference_noise": audit.noise,
                "rmse": error,
                "passed": error <= study.limit,
            })
    return trials


def describe(study, setup, groups, pool, session):
    backends = {device.backend for device in setup.plan.devices}
    threads = {device.tuning for device in setup.plan.devices if device.backend == "cpu"}
    hashes = source_hashes()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        hashes[f"experiments/{path.name}"] = digest(path.read_bytes())
    return {
        "schema": "payoff-1",
        "status": "incomplete",
        "utc_start": datetime.now(UTC).isoformat(),
        **asdict(study),
        "baseline": study.baseline,
        "methods": study.methods,
        "backend": next(iter(backends)) if len(backends) == 1 else "mixed",
        "threads": next(iter(threads)) if len(threads) == 1 else None,
        "plan": asdict(setup.plan),
        "ranks": setup.cluster.size,
        "hosts": len(set(session.hosts)) if session else 1,
        "energy_sources": groups,
        "machine": machine(),
        "workers": pool.inventory,
        "cluster": pool.cluster,
        "code_sha256": hashes,
        "warmup_seed": WARMUP_SEED,
        "audits": {},
    }


def run(study: Study, args: argparse.Namespace, session: WindowSession | None) -> int:
    setup, sources = resources(args, session)
    energy = EnergyWindow(session, sources)
    scenes = {v: v if v in SCENES else load_view(v) for v in study.views}
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    (out / "previews").mkdir()
    trials = []
    with pool_for(setup, session) as pool:
        pool.open((setup.plan,))
        manifest = describe(study, setup, sources, pool, session)
        write_json(out / "manifest.json", manifest)
        for i, (view, scene) in enumerate(scenes.items(), 1):
            print(f"[{i}/{len(scenes)}] {view} | warm-up and audit references", flush=True)
            frame = Frame(study.algorithm, scene, study.width, study.height)
            renderer = Renderer(pool, frame, setup.plan, list(range(study.height)))
            linear = out / "linear" / view if args.save_linear else None
            if linear:
                linear.mkdir(parents=True)
            warmup = time.perf_counter_ns()
            renderer.render(WARMUP_SEED, 0, 1, study.depth)
            warmup_ms = (time.perf_counter_ns() - warmup) / 1e6
            audit = reference(renderer, study, linear)
            manifest["audits"][view] = {
                "family": BY_NAME[view].family if view in BY_NAME else view,
                "scene": frame.scene_key,
                "references": audit.records,
                "reference_noise": audit.noise,
                "load_and_warmup_ms": warmup_ms,
                "row_counts": pool.row_counts,
            }
            write_json(out / "manifest.json", manifest)
            for seed in study.seeds:
                rows = run_block(renderer, study, view, seed, energy, audit, out, linear)
                trials.extend(rows)
                write_csv(out / "trials.csv", trials)
                row = next(item for item in rows if item["method"] == "reuse")
                print(
                    f"  seed {seed} | reuse {row['spp']} spp | RMSE {row['rmse']:.5f} | "
                    f"{'PASS' if row['passed'] else 'FAIL'}",
                    flush=True,
                )
    summary, views, paired = summarize(trials, study.baseline)
    write_csv(out / "summary.csv", summary)
    write_csv(out / "views.csv", views)
    write_csv(out / "paired.csv", paired)
    write_report(out, manifest, summary, views)
    manifest.update(status="complete", utc_end=datetime.now(UTC).isoformat())
    write_json(out / "manifest.json", manifest)
    for result in summary:
        print(f"{result['method']:12} {result['mean_ms']:10.2f} ms  "
              f"{result['passed']}/{result['cases']} within RMSE limit")
    print(out / "report.html")
    return 0


def main(argv: list[str] | None = None) -> int:
    study, args = arguments(argv)
    if args.mpi:
        return launch(lambda session: run(study, args, session), session_type=WindowSession)
    return run(study, args, None)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, RuntimeError) as error:
        sys.exit(f"Payoff: {error}")
