"""Small paired path-tracing experiment. The decision never receives an audit image."""
from __future__ import annotations

import argparse
import hashlib
import math
import random
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import mean, median
from time import perf_counter_ns

from experiments.catalog import BY_NAME, load_view
from experiments.payoff import EnergyWindow, Renderer
from experiments.progressive import Decision, execute, merge
from gfxhpc.config import Frame
from gfxhpc.images import rmse
from gfxhpc.records import machine, source_hashes, write_csv, write_json
from gfxhpc.rendering import uniform_plan
from gfxhpc.workers import Pool

# Offsets in scene units. Move eye and target together. The original view is a control.
VIEWS = {
    "platform-control": ("subway-platform", (0.0, 0.0, 0.0)),
    "platform-moved": ("subway-platform", (0.0, 0.0, 0.75)),
    "bistro-moved": ("bistro-interior", (0.15, 0.0, 0.0)),
    "emerald-moved": ("emerald-square", (0.0, 0.0, -0.5)),
    "sponza-moved": ("sponza-intel", (0.0, 0.0, 0.25)),
}
DEFAULT = tuple(VIEWS)[:3]
METHODS = tuple(f"fixed-{n}" for n in (4,6,8,10,12,14,16,24,32)) + ("reuse", "reuse20", "gate")
SEEDS = (42611, 58271, 62347, 75641)  # Matched control followed by three new seeds.
REFS = (9901201, 9913457)
ORDER = 926457
LIMIT = 0.14
FACTOR = 0.7
WARM = 753019


@dataclass(frozen=True)
class ProbeProfile:
    """Camera positions, candidate methods and streams for a single experiment."""

    views: dict[str, tuple[str, tuple[float, float, float]]]
    methods: tuple[str, ...]
    seeds: tuple[int, ...]
    refs: tuple[int, int]
    warm: int
    order: int


def moved(scene, delta):
    if not any(delta):
        return scene
    items = scene.payload.split()
    for i in range(6):
        items[i] = format(float(items[i]) + delta[i % 3], ".9g")
    payload = " ".join(items)
    key = hashlib.sha256(f"{payload} {scene.mesh.sha256}".encode("ascii")).hexdigest()
    return replace(scene, payload=payload, sha256=key)


def decide(method, draw):
    if method not in METHODS:
        raise ValueError(method)
    if method == "gate":
        a, b = draw(0, 2), draw(2, 2)
        error = rmse(a, b) / 2
        image = merge(a, b, 2, 2)
        if error <= FACTOR * LIMIT:
            return Decision(image, 4, error, error)
        return Decision(merge(image, draw(4, 12), 4, 12), 16, error / 2, error)
    if method == "reuse20":
        result = execute("reuse", draw, 4, 32, LIMIT / 1.2)
        return replace(result, prediction=1.2 * result.prediction)
    return execute(method, draw, 4, 32, LIMIT)


def aggregate(rows, repeats, *, methods=METHODS):
    blocks = defaultdict(list)
    for row in rows:
        blocks[row["view"], row["seed"], row["method"]].append(row)
    paired = []
    for view, seed in sorted({k[:2] for k in blocks}):
        for method in methods:
            block = blocks[view, seed, method]
            if len(block) != repeats or {r["repeat"] for r in block} != set(range(1, repeats+1)):
                raise ValueError("Incomplete block")
            if len({r["sha256"] for r in block}) != 1:
                raise ValueError("Unstable repeated output")
            item = {k: v for k, v in block[0].items() if k not in ("position", "repeat")}
            item["ms"] = median(r["ms"] for r in block)
            if item["energy_j"] is not None:
                item["energy_j"] = median(r["energy_j"] for r in block)
            paired.append(item)
    return paired


def summarize(paired, *, methods=METHODS):
    result = []
    names = sorted({r["view"] for r in paired})
    for subset in [*names, "moved", "all"]:
        data = [r for r in paired if r["view"] == subset or subset == "all"
                or (subset == "moved" and r["view"].endswith("-moved"))]
        if not data:
            continue
        base = {(r["view"], r["seed"]): r for r in data if r["method"] == "fixed-16"}
        for method in methods:
            group = [r for r in data if r["method"] == method]
            pairs = [(r, base[r["view"], r["seed"]]) for r in group]
            cost = mean(r["ms"] for r in group)
            success = sum(r["passed"] for r in group)
            result.append(dict(
                view=subset, method=method, cases=len(group), passed=success,
                lost_vs_16=sum(b["passed"] and not r["passed"] for r, b in pairs),
                gained_vs_16=sum(not b["passed"] and r["passed"] for r, b in pairs),
                false_accepts=None if method.startswith("fixed") else
                    sum(r["prediction"] <= LIMIT and not r["passed"] for r in group),
                mean_spp=mean(r["spp"] for r in group), mean_ms=cost,
                mean_rmse=mean(r["rmse"] for r in group),
                max_rmse=max(r["rmse"] for r in group),
                saved_vs_16_pct=100*(1-cost/mean(r["ms"] for r in base.values())),
                mean_j=None if group[0]["energy_j"] is None else mean(r["energy_j"] for r in group),
            ))
    return result


def perform(args, *, profile: ProbeProfile | None = None):
    if profile is None:
        profile = ProbeProfile(VIEWS, METHODS, SEEDS, REFS, WARM, ORDER)
    out = args.out
    out.mkdir(exist_ok=False, parents=True)
    plan = uniform_plan(1, args.backend, threads=args.threads if args.backend == "cpu" else None)
    energy = EnergyWindow(None, {0: args.energy_source})
    seeds = profile.seeds[:args.seeds]
    manifest = dict(status="incomplete", methods=profile.methods, seeds=seeds, refs=profile.refs, warm=profile.warm,
                    limit=LIMIT, gate_factor=FACTOR, order_seed=profile.order, depth=3, ref_depth=6,
                    ref_spp=args.ref_spp, width=args.width, height=args.height,
                    repeats=args.repeats, energy_sources=args.energy_source,
                    machine=machine(), code=source_hashes(), views={})
    for path in (Path(__file__), Path(__file__).with_name("progressive.py"),
                 Path(__file__).with_name("payoff.py"), Path(__file__).with_name("catalog.py")):
        manifest["code"]["experiments/" + path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    trials = []
    with Pool() as pool:
        pool.open((plan,))
        manifest["worker"] = pool.inventory
        manifest["device"] = str(plan)
        write_json(out/"manifest.json", manifest)
        for label in args.views:
            name, delta = profile.views[label]
            scene = moved(load_view(name), delta)
            frame = Frame("path", scene, args.width, args.height)
            renderer = Renderer(pool, frame, plan, list(range(args.height)))
            print(f"{label} | wczytuję geometrię i liczę dwa obrazy odniesienia. Ten etap może potrwać kilka minut.", flush=True)
            renderer.render(profile.warm, 0, 2, 3)
            refs = [renderer.render(seed, 0, args.ref_spp, 6) for seed in profile.refs]
            reference = merge(*refs, 1, 1)
            noise = rmse(*refs) / 2
            meta = dict(family=BY_NAME[name].family, source=name, shift=delta, scene=scene.sha256,
                        mesh=scene.mesh.sha256, reference_noise=noise,
                        reference_sha256=[hashlib.sha256(im).hexdigest() for im in refs])
            manifest["views"][label] = meta
            write_json(out/"manifest.json", manifest)
            if args.save_linear:
                folder = out/"linear"/label
                folder.mkdir(parents=True)
                for s, img in zip(profile.refs, refs):
                    (folder/f"ref-{s}.rgb32f").write_bytes(img)
            for seed in seeds:
                def draw(offset, count):
                    return renderer.render(seed, offset, count, 3)

                for rep in range(1, args.repeats+1):
                    methods = list(profile.methods)
                    random.Random(f"{profile.order}/{label}/{seed}/{rep}").shuffle(methods)
                    for position, method in enumerate(methods, 1):
                        energy.begin()
                        try:
                            start = perf_counter_ns()
                            decision = decide(method, draw)
                            ms = (perf_counter_ns()-start)/1e6
                        finally:
                            domains = energy.end()
                        error = rmse(decision.image, reference)
                        joules = sum(domains.values()) if domains else None
                        if joules is not None and (not math.isfinite(joules) or joules <= 0):
                            raise ValueError("Invalid energy measurement")
                        if args.save_linear and rep == 1:
                            (folder/f"{seed}-{method}.rgb32f").write_bytes(decision.image)
                        trials.append(dict(view=label, seed=seed, repeat=rep, position=position,
                                           method=method, spp=decision.spp, ms=ms, energy_j=joules,
                                           pilot_error=decision.pilot_error, prediction=decision.prediction,
                                           rmse=error, passed=error <= LIMIT, reference_noise=noise,
                                           sha256=hashlib.sha256(decision.image).hexdigest()))
                write_csv(out/"raw.csv", trials)
                print(f"{label} | ziarno {seed} | pomiar {len(trials)} z {len(args.views)*len(seeds)*len(profile.methods)*args.repeats}", flush=True)
            cases = aggregate(trials, args.repeats, methods=profile.methods)
            write_csv(out/"paired.csv", cases)
            write_csv(out/"summary.csv", summarize(cases, methods=profile.methods))
    manifest["status"] = "complete"
    write_json(out/"manifest.json", manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--views", nargs="+", choices=tuple(VIEWS), default=DEFAULT)
    parser.add_argument("--backend", choices=("cpu", "amd", "cuda", "nvidia"), default="cpu")
    parser.add_argument("--threads", type=int, default=7)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seeds", type=int, choices=range(1, len(SEEDS)+1), default=len(SEEDS))
    parser.add_argument("--ref-spp", type=int, default=256)
    parser.add_argument("--width", type=int, default=64)
    parser.add_argument("--height", type=int, default=36)
    parser.add_argument("--energy-source", action="append", default=[])
    parser.add_argument("--save-linear", action="store_true")
    args = parser.parse_args()
    if (len(set(args.views)) != len(args.views) or args.repeats < 1 or args.threads < 1
            or not 1 <= args.width <= 16384 or not 1 <= args.height <= 16384
            or not 33 <= args.ref_spp <= 1048576):
        parser.error("Check unique views, dimensions, repeats, threads and reference count")
    perform(args)


if __name__ == "__main__":
    main()
