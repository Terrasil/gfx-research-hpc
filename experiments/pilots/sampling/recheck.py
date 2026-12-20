"""Recompute all metrics from the supplied data. No renderer or assets needed."""
import argparse
from pathlib import Path

from .analyze import analyze
from .audit_check import check
from .audit_motion import audit
from .screen import report
from .spatial import analyze as spatial_analysis

HERE = Path(__file__).resolve().parent


def recheck(source, destination):
    if destination.resolve().is_relative_to(HERE.parents[2]):
        raise ValueError("Choose a results directory outside the research repository.")
    destination.mkdir(parents=True, exist_ok=False)
    analyze(source / "data", HERE / "history.json", destination)
    spatial_analysis(source / "data", HERE / "maps.npz", destination)
    report(source / "data", destination)
    audit(source / "rotation", destination)
    check(source, destination)
    print(f"OK: {destination.resolve()}")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O to enable integrity checks.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    recheck(args.source, args.out)
