"""Recompute the supplementary sensitivity results with new independent references."""
from pathlib import Path
from statistics import median, mean

import numpy as np

from .confirm import NEW_SEEDS
from .screen import read
from .spatial import write_csv, rmse
from .motion import TEST_SEEDS
from .run import SEEDS


def check(source, out):
    out.mkdir(exist_ok=True, parents=True)
    ref = {}
    diagnostics = []
    for case in ("sponza-intel-0", "sponza-intel-8", "subway-platform-0"):
        a, b = np.load(source / "check" / f"{case}.npy").astype(float)
        assert np.isfinite(a).all() and np.isfinite(b).all()
        ref[case] = (a+b)/2
        diagnostics.append(dict(case=case, noise=rmse(a,b)/2))
    write_csv(out / "new_reference.csv", diagnostics)

    with np.load(source / "data/sponza-intel.npz") as archive:
        values = [rmse(archive[r["key"]], ref["sponza-intel-0"])
                  for r in read(source / "data/times.csv")
                  if r["view"] == "sponza-intel" and r["role"] == "grid"]
        assert len(values) == 12 * len(SEEDS)
    outcomes = [dict(group="initial-grid", cases=len(values), passed=sum(e<=.14 for e in values),
                     min_error=min(values), mean_error=mean(values))]
    with np.load(source / "rotation/sponza-intel.npz") as archive:
        for method in ("uniform", "stale", "projected", "online", "selective"):
            values = [rmse(archive[f"{s}_{method}"], ref["sponza-intel-8"]) for s in TEST_SEEDS]
            outcomes.append(dict(group=method, cases=len(values), passed=sum(e<=.14 for e in values),
                                 min_error=min(values), mean_error=mean(values)))
    write_csv(out / "sponza_check.csv", outcomes)

    rows = read(source / "check/control.csv")
    summary = []
    with np.load(source / "check/platform.npz") as archive:
        for method in ("fixed-8", "fixed-16", "reuse", "reuse-20", "transfer"):
            subset = [r for r in rows if r["method"] == method]
            assert {int(r["seed"]) for r in subset} == set(NEW_SEEDS) and len(subset) == 12
            for record in subset:
                pixels = archive[record["seed"] + "_" + method]
                error = rmse(pixels, ref["subway-platform-0"])
                assert abs(error-float(record["rmse"])) < 1e-10
                assert (error <= .14) == bool(int(record["passed"]))
                if method.startswith("fixed"):
                    continue
                count = int(record["spp"])
                if count in (8,16):
                    target = archive[record["seed"] + "_fixed-" + str(count)]
                    np.testing.assert_allclose(pixels, target, rtol=2e-6, atol=1e-7)
            summary.append(dict(method=method, passed=sum(int(r["passed"]) for r in subset),
                                mean_ms=mean(float(r["ms"]) for r in subset),
                                median_ms=median(float(r["ms"]) for r in subset),
                                mean_rmse=mean(float(r["rmse"]) for r in subset),
                                mean_spp=mean(int(r["spp"]) for r in subset)))
    write_csv(out / "platform_check.csv", summary)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    check(args.source, args.out)
