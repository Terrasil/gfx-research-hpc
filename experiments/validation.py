"""Check CPU equivalence for every listed view, full images and sparse subsets."""

import argparse
from dataclasses import replace
from pathlib import Path

from gfxhpc.config import load_config
from gfxhpc.mpi import launch
from gfxhpc.records import source_hashes, write_json
from gfxhpc.verify import verify

from .catalog import BY_NAME, NAMES, PUBLIC, ROOT, select


def main(session) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--public-only", action="store_true")
    scope.add_argument("--views", nargs="+", choices=NAMES)
    parser.add_argument("--references", action="store_true")
    parser.add_argument("--profile", type=Path, help="Override the default two-rank CPU plan")
    parser.add_argument("--tolerance", type=float, default=0.001)
    args = parser.parse_args()
    scenes = select(args.views or (PUBLIC if args.public_only else NAMES))
    args.out.mkdir(exist_ok=False, parents=True)
    results = []
    write_json(args.out / "sources.json", source_hashes())
    for name, view in scenes.items():
        path = args.profile or ROOT / "configs" / "benchmarks" / f"{name}.toml"
        profile = load_config(path)
        for algorithm in ("path", "ao"):
            workload = replace(profile.workload, scene=view, algorithm=algorithm)
            if algorithm == "ao":
                workload = replace(workload, depths=(1,), reference_depth=1)
            config = replace(profile, workload=workload)
            report = verify(config, args.references, args.tolerance, session=session)
            report.update(
                family=BY_NAME[name].family,
                geometry_sha256=view.mesh.sha256,
                seed=workload.seed,
                samples=min(workload.samples),
                depth=max(workload.depths),
                width=workload.width,
                height=workload.height,
                pilot_rows=config.search.pilot_rows,
                order_seed=config.search.order_seed,
            )
            write_json(args.out / f"{name}-{algorithm}.json", report)
            results.append(report["passed"])
            print(name, algorithm, "PASS" if report["passed"] else "FAIL", flush=True)
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(launch(main))
