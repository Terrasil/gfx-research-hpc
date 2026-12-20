"""Command-line entry point. Run from a checkout or an extracted release."""

import argparse
import json
import subprocess
import sys
import time
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("Python 3.11 or newer is required.")

from gfxhpc.build import BACKENDS, BUILD, ROOT, compile_worker
from gfxhpc.calibrate import calibrate
from gfxhpc.compare import compare
from gfxhpc.config import ALGORITHMS, STRATEGIES, load_config, resolve_scene
from gfxhpc.diagnostics import doctor
from gfxhpc.execution import Session, prevent_parallel_writers
from gfxhpc.experiment import run
from gfxhpc.rendering import render, uniform_plan
from gfxhpc.verify import verify


def add_render_command(commands) -> None:
    image = commands.add_parser("render", help="Render one image without a grid or reference")
    image.add_argument("scene", help="Built-in scene name or path to a scene TOML file")
    image.add_argument("--out", type=Path, required=True, help="PNG preview or linear .rgb32f")
    image.add_argument("--width", type=int, default=640)
    image.add_argument("--height", type=int, default=360)
    image.add_argument("--samples", type=int, default=16)
    image.add_argument("--depth", type=int, help="Defaults to 4 for path tracing, 1 for AO")
    image.add_argument("--algorithm", choices=ALGORITHMS, default="path")
    image.add_argument("--seed", type=int, default=514)
    image.add_argument("--backend", choices=BACKENDS, default="cpu")
    image.add_argument("--threads", type=int, help="CPU threads per MPI rank, default 4")
    image.add_argument("--block", type=int, help="GPU threads per block, default 128")
    image.add_argument("--index", type=int, help="Local GPU index, default 0")


def arguments(distributed: bool) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="GFX Research HPC | distributed computing, rendering and experiments",
        prog="python -m gfxhpc.mpi" if distributed else "python -m gfxhpc",
    )
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("doctor", help="Probe workers and read-only energy sources")
    if not distributed:
        build = commands.add_parser("build", help="Compile a native worker")
        build.add_argument("backend", choices=BACKENDS, nargs="?", default="cpu")
        build.add_argument("--arch", help="GPU architecture, for example gfx1100 or sm_86")
        commands.add_parser("test", help="Build and run CPU integration and unit tests")
        demo = commands.add_parser(
            "demo", help="Build the CPU executable and run a small full grid"
        )
        demo.add_argument("--out", type=Path)
    add_render_command(commands)
    start = commands.add_parser("run", help="Run an experiment")
    start.add_argument("config", type=Path)
    start.add_argument("--out", type=Path)
    start.add_argument("--strategy", choices=STRATEGIES)
    start.add_argument("--prior", type=Path, help="Grid directory from a different scene")
    start.add_argument("--scene", help="Override scene name or TOML file")
    start.add_argument(
        "--seed", type=int, help="Override the image seed for an independent replication"
    )
    check = commands.add_parser("verify", help="Check all plans against identical CPU samples")
    check.add_argument("config", type=Path)
    check.add_argument("--references", action="store_true")
    check.add_argument("--tolerance", type=float, default=0.001)
    check.add_argument("--cpu-tolerance", type=float, default=0.0)
    calibration = commands.add_parser("calibrate", help="Estimate work shares from solo throughput")
    calibration.add_argument("config", type=Path)
    series = commands.add_parser("study", help="Compare search methods for multiple seeds")
    series.add_argument("config", type=Path)
    series.add_argument("--source", default="open", help="Source scene name or TOML file")
    series.add_argument("--seeds", type=int, nargs="+")
    series.add_argument("--out", type=Path, required=True)
    comparison = commands.add_parser("compare", help="Score a search against a complete grid")
    comparison.add_argument("grid", type=Path)
    comparison.add_argument("alternative", type=Path)
    return parser.parse_args()


def print_json(data: dict) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))


def render_image(args: argparse.Namespace, session: Session | None) -> None:
    if args.out.suffix.lower() not in {".png", ".rgb32f"}:
        raise ValueError("Choose .png or .rgb32f for the output")
    plan = uniform_plan(
        session.size if session else 1,
        args.backend,
        threads=args.threads,
        index=args.index,
        block=args.block,
    )
    start = time.perf_counter_ns()
    image = render(
        args.scene,
        width=args.width,
        height=args.height,
        samples=args.samples,
        depth=args.depth,
        algorithm=args.algorithm,
        seed=args.seed,
        plan=plan,
        session=session,
    )
    image.save(args.out)
    print_json(
        {
            "output": str(args.out),
            "sha256_rgb32f": image.sha256,
            "load_ms": image.load_ms,
            "prepare_ms": image.prepare_ms,
            "render_ms": image.time_ms,
            "total_ms": (time.perf_counter_ns() - start) / 1e6,
            "row_counts": image.row_counts,
        }
    )


def run_experiment(args: argparse.Namespace, session: Session | None) -> None:
    if args.action == "demo":
        compile_worker("cpu")
        config = load_config(ROOT / "configs/demo.toml")
        prior = None
    else:
        config = load_config(args.config, args.strategy)
        prior = args.prior
        work = config.workload
        if args.scene:
            work = replace(work, scene=resolve_scene(args.scene))
        if args.seed is not None:
            if not 0 <= args.seed < 2**32 or args.seed == work.reference_seed:
                raise ValueError("Use a uint32 seed different from the reference seed")
            work = replace(work, seed=args.seed)
        config = replace(config, workload=work)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    destination = args.out or ROOT / "results" / f"{stamp}_{config.search.strategy}"
    summary = run(config, destination, prior, session=session)
    front = [row["id"] for row in summary["rows"] if row["pareto"]]
    print("Feasible Pareto set:", ", ".join(front) or "empty")
    print("Report:", (destination / "report.html").resolve())


def main(session: Session | None = None) -> int:
    if session is None:
        prevent_parallel_writers()
    args = arguments(session is not None)
    if args.action == "build":
        compile_worker(args.backend, args.arch)
    elif args.action == "doctor":
        print_json(session.doctor() if session else doctor())
    elif args.action == "test":
        compile_worker("cpu")
        if (BUILD / "CTestTestfile.cmake").exists():
            subprocess.run(["ctest", "-C", "Release", "--output-on-failure"], cwd=BUILD, check=True)
        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
        passed = unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()
        return 0 if passed else 1
    elif args.action == "render":
        render_image(args, session)
    elif args.action == "calibrate":
        print_json(calibrate(load_config(args.config), session=session))
    elif args.action == "study":
        from gfxhpc.study import study

        config = load_config(args.config)
        study(config, args.source, args.seeds or [config.workload.seed], args.out, session=session)
    elif args.action == "compare":
        print_json(compare(args.grid, args.alternative))
    elif args.action == "verify":
        result = verify(
            load_config(args.config),
            args.references,
            args.tolerance,
            cpu_tolerance=args.cpu_tolerance,
            session=session,
        )
        print_json(result)
        return 0 if result["passed"] else 1
    else:
        run_experiment(args, session)
    return 0
