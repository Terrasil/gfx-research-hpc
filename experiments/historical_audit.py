"""Recompute the two studies from retained measurements, without compilers, MPI or assets."""
import csv
import hashlib
import itertools
import json
import math
import statistics
from statistics import mean
import argparse
from collections import defaultdict
from pathlib import Path

from experiments.stop_probe import aggregate, summarize
from experiments.series_a import PROFILE
from experiments.progressive import merge
from gfxhpc.images import rmse
from gfxhpc.records import write_csv

METHODS = PROFILE.methods
HERE: Path


def expect(ok, label):
    if not ok:
        raise ValueError(f"Verification failed: {label}")


def read(path):
    with (HERE/path).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_stop():
    root = HERE/"stop"
    manifest = json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    expect(manifest["status"]=="complete", "unfinished data")
    expect(list(METHODS)==manifest["methods"], "method list")
    expect(tuple(manifest["seeds"]) == PROFILE.seeds, "seed list")
    expect(set(manifest["views"]) == set(PROFILE.views), "view list")
    expect(manifest["repeats"] == 3, "repeats")
    refs = {}
    for view, meta in manifest["views"].items():
        folder = root/"linear"/view
        images = [folder/f"ref-{s}.rgb32f" for s in manifest["refs"]]
        expect([digest(p) for p in images]==meta["reference_sha256"], "reference hashes")
        a,b = [p.read_bytes() for p in images]
        expect(rmse(a,b)/2 == meta["reference_noise"], "reference noise")
        refs[view] = merge(a,b,1,1)
    raw = read("stop/raw.csv")
    cases = set(itertools.product(refs, manifest["seeds"], METHODS, range(1,manifest["repeats"]+1)))
    for r in raw:
        for k in ("repeat", "seed", "spp", "position"):
            r[k] = int(r[k])
        for k in ("rmse", "ms", "pilot_error", "prediction", "reference_noise", "energy_j"):
            r[k] = float(r[k]) if r[k] else None
        expect(r["passed"] in ("True","False"), "boolean")
        r["passed"] = r["passed"]=="True"
        view, seed, method = r["view"], r["seed"], r["method"]
        cases.remove((view,seed,method,r["repeat"]))
        expect(r["ms"]>0 and math.isfinite(r["ms"]), "duration")
        if r["repeat"]!=1:
            continue
        folder = root/"linear"/view
        path = folder/f"{seed}-{method}.rgb32f"
        expect(digest(path)==r["sha256"], "image hash")
        err = rmse(path.read_bytes(),refs[view])
        expect(math.isclose(err,r["rmse"], abs_tol=1e-12), "image error")
        expect((err<=manifest["limit"])==r["passed"], "quality flag")
        if not method.startswith("fixed") and r["spp"] in (4,8,16):
            same = folder/f"{seed}-fixed-{r['spp']}.rgb32f"
            expect(rmse(path.read_bytes(), same.read_bytes()) < 2e-6, "sample reuse")
    expect(not cases, "missing measurements")
    paired = aggregate(raw,manifest["repeats"], methods=METHODS)
    for filename, rows in [("paired",paired),("summary",summarize(paired, methods=METHODS))]:
        recorded = read(f"stop/{filename}.csv")
        expect(len(recorded)==len(rows), "summary row count")
        for a,b in zip(rows,recorded):
            for k,v in a.items():
                if isinstance(v,float):
                    expect(math.isclose(v,float(b[k]),abs_tol=1e-9),k)
                else:
                    expect(("" if v is None else str(v))==b[k],k)
    print(f"Path tracing: {len(raw)} runs, {len(paired)} distinct outputs by method and case verified.")


def visibility():
    counts = {}
    for fn in ("visibility.csv","visibility-check.csv"):
        for r in read(fn):
            key = r["view"],int(r["seed"]),r["policy"]
            expect(key not in counts and int(r["false_skips"])==0, "visibility")
            counts[key] = tuple(int(r[k]) for k in ("left_to_right","right_to_left","shadow_rays"))
            expect(sum(counts[key][:2])==int(r["queries"]), "request total")
    expect(len(counts)==96,"number of policies")
    for v,s in {(k[0],k[1]) for k in counts}:
        numbers = [sum(counts[v,s,m][:2]) for m in
                   ("local_first","bvh0","bvh2","bvh4","bvh6","bvh8","bvh10","replica")]
        expect(numbers==sorted(numbers,reverse=True) and numbers[-1]==0, "nested query counts")
    print("Visibility: 96 records verified.")
    return counts


def mpi(counts):
    raw = read("mpi.csv")
    stats = defaultdict(list)
    identities = {}
    view_names = {k[0] for k in counts}
    methods = ["bvh0","bvh6","bvh10","select","replica"]
    remaining = set(itertools.product(view_names,[8293,12973,64499],[64,4096],methods,range(1,6)))
    for r in raw:
        view, m = r["view"],r["method"]
        seed, batch, rep, left, right, rounds, nr, b = [int(r[k]) for k in
            ("seed","batch","repeat","left_queries","right_queries","rounds","shadow_rays","payload_bytes")]
        remaining.remove((view,seed,batch,m,rep))
        expect(rounds==math.ceil(max(left,right)/batch),"rounds")
        expect(b==(0 if m=="replica" else 8+29*(left+right)),"payload")
        expect(int(r["messages"])==(0 if m=="replica" else 2+4*rounds),"messages")
        key = view,seed,m
        data = (left,right,nr,r["depth_left"],r["depth_right"])
        expect(identities.setdefault(key,data)==data, "repeatability")
        if seed!=64499:
            for i,depth in enumerate(data[3:]):
                policy = "replica" if m=="replica" else "bvh"+depth
                ref = counts[view,seed,policy]
                expect(nr==ref[2] and data[i]==ref[i], "MPI vs standalone counts")
        ms = float(r["ms"])
        expect(math.isfinite(ms) and ms>0,"timing")
        stats[view,batch,m,seed].append(ms)
    expect(not remaining, "missing MPI measurements")
    result = []
    for view in sorted(view_names):
        for batch in (64,4096):
            def medians(m):
                return [statistics.median(stats[view,batch,m,s]) for s in (8293,12973,64499)]
            for m in methods:
                values = medians(m)
                ms = statistics.mean(values)
                base = statistics.mean(medians("bvh0"))
                result.append(dict(view=view,batch=batch,method=m,mean_of_seed_medians_ms=ms,
                                   saved_vs_bvh0_pct=100*(1-ms/base),min_seed_ms=min(values),
                                   max_seed_ms=max(values)))
    print(f"MPI: {len(raw)} runs and {len(result)} aggregates verified.")
    return result


def frame_budget():
    table = defaultdict(dict)
    for r in read("stop/paired.csv"):
        if r["method"].startswith("fixed-"):
            table[r["view"],int(r["spp"])][int(r["seed"])] = (float(r["ms"]),r["passed"]=="True")
    names = sorted({v for v,n in table})
    spp = sorted({n for v,n in table})
    seeds = sorted({s for row in table.values() for s in row})
    def choose(views, training):
        return min((n for n in spp if all(table[v,n][s][1] for v in views for s in training)), default=None)
    global_n = choose(names,seeds)
    if global_n is None:
        print("No shared fixed sample count met the quality limit. Savings are undefined.")
        return
    baseline = mean(table[v,global_n][s][0] for v in names for s in seeds)
    for label in ("same seeds", "leave one seed out"):
        trials = []
        for v in names:
            counts = []
            for s in seeds:
                tr = seeds if label=="same seeds" else [t for t in seeds if t!=s]
                n = choose([v],tr)
                counts.append(n)
                trials.append(table[v,n][s])
            print(label, v, counts)
        cost = mean(t for t,ok in trials)
        print(f"{label} | passed {sum(ok for t,ok in trials)}/{len(trials)} | "
              f"{cost:.2f} ms vs {baseline:.2f} ms, difference {100*(1-cost/baseline):.2f}%")
    print("Both diagnostics exclude the cost of obtaining the historical grid and references.")


def communication():
    raw = read("mpi.csv")
    times = read("mpi-summary.csv")
    def count(m):
        return sum(int(r["left_queries"])+int(r["right_queries"]) for r in raw
                   if r["method"]==m and r["repeat"]=="1" and r["batch"]=="64")
    print("bvh0 to bvh10, requests:", count("bvh0"), count("bvh10"),
          f"reduction {100*(1-count('bvh10')/count('bvh0')):.2f}%")
    data = defaultdict(dict)
    for r in times:
        data[r["method"],r["batch"]][r["view"]] = float(r["mean_of_seed_medians_ms"])
    for batch in ("64","4096"):
        baseline = sum(data["bvh0",batch].values())
        for (m,b),v in data.items():
            if b==batch:
                total = sum(v.values())
                print(f"{b:>4} {m:>7} | {total:8.2f} ms | saved vs bvh0 {100*(1-total/baseline):6.2f}%")
    options = {k:v for k,v in data.items() if k[0] in ("bvh0","bvh6","bvh10")}
    best,rule = min((sum(t.values()),k) for k,t in options.items())
    retrospective = sum(min(t[v] for t in options.values()) for v in options[rule])
    print(f"Best shared setting {rule}: {best:.2f} ms. In-sample best per view: "
          f"{retrospective:.2f} ms. Difference {100*(1-retrospective/best):.2f}%.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--create-summary", action="store_true")
    mode.add_argument("--local-only", action="store_true")
    args = parser.parse_args()
    HERE = args.results.resolve()
    if args.local_only:
        verify_stop()
        visibility()
        frame_budget()
    elif args.create_summary:
        path = HERE/"mpi-summary.csv"
        if path.exists():
            raise SystemExit("Summary already exists")
        write_csv(path, mpi(visibility()))
    else:
        verify_stop()
        rows = mpi(visibility())
        saved = read("mpi-summary.csv")
        expect(len(rows)==len(saved),"MPI summary size")
        for a,b in zip(rows,saved):
            for k,v in a.items():
                expect(math.isclose(v,float(b[k]),abs_tol=1e-9) if isinstance(v,float)
                       else str(v)==b[k], "MPI summary")
        print("OK")
        frame_budget()
        communication()
