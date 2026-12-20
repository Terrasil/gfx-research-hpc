"""Focused follow-up on the two problematic views using a new 2 x 256 spp reference."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import sys
from time import perf_counter_ns

import numpy as np

from .motion import rotate, ANGLE
from .run import WIDTH, HEIGHT, Request, render
from .policies import Sample, calibrate, keep_samples
from .spatial import write_csv, rmse

NEW_SEEDS = (15601, 16103, 17531, 18661, 19073, 19861, 27109, 28201, 29509, 30707, 31393, 32533)
REF_SEEDS = (1615017, 8385477)
ROWS = list(range(HEIGHT))


def collect(project, out, history):
    sys.path[:0] = [str(project), str(project.parent / "hiphpclib" / "src")]
    from experiments.catalog import load_view
    from gfxhpc.config import Frame
    from gfxhpc.rendering import uniform_plan
    from gfxhpc.workers import Pool

    out.mkdir(exist_ok=False, parents=True)
    plan = uniform_plan(1, threads=8)
    with Pool() as pool:
        pool.open((plan,))
        for name in ("sponza-intel", "subway-platform"):
            scene = load_view(name)
            for angle in ((0, ANGLE) if name == "sponza-intel" else (0,)):
                view = rotate(scene, angle)[0] if angle else scene
                frame = Frame("path", view, WIDTH, HEIGHT)
                render(pool, frame, plan, Request("warm", 3, 2), ROWS, 3113)
                buffers = []
                for seed in REF_SEEDS:
                    image, _ = render(pool, frame, plan, Request("ref", 6, 256), ROWS, seed)
                    buffers.append(image)
                    print(name, angle, seed, flush=True)
                np.save(out / f"{name}-{int(angle)}.npy", np.stack(buffers))
            if name == "subway-platform":
                probe(pool, plan, frame, out, history, np.mean(buffers, axis=0, dtype=float))


def probe(pool, plan, frame, out, history, reference):
    rng = random.Random(67518)
    factor, _, _ = calibrate(history, "subway-platform")
    policies = {"reuse": 1., "reuse-20": 1.2, "transfer": factor}
    records = []
    images = {}
    for seed in NEW_SEEDS:
        methods = ["fixed-8", "fixed-16", *policies]
        rng.shuffle(methods)
        for pos, method in enumerate(methods):
            start = perf_counter_ns()
            if method in policies:
                def draw(count, offset):
                    job = Request("segment", 3, count, offset)
                    data, _ = render(pool, frame, plan, job, ROWS, seed)
                    return data.astype(float)
                a, b = draw(2, 0), draw(2, 2)
                estimate = rmse(a, b) * policies[method]
                n = 4
                image = (a+b)/2
                while n < 32 and estimate / np.sqrt(n) > .14:
                    image = (image + draw(n, n))/2
                    n *= 2
            else:
                n = int(method.split("-")[1])
                image, _ = render(pool, frame, plan, Request("fixed", 3, n), ROWS, seed)
            ms = (perf_counter_ns()-start)/1e6
            err = rmse(image, reference)
            records.append(dict(seed=seed, method=method, position=pos, spp=n,
                                ms=ms, rmse=err, passed=int(err <= .14)))
            images[f"{seed}_{method}"] = image
        print("platform", seed, flush=True)
    write_csv(out / "control.csv", records)
    np.savez_compressed(out / "platform.npz", **images)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    prior = json.loads(Path(__file__).with_name("history.json").read_text())
    collect(args.project.resolve(), args.out, prior)
