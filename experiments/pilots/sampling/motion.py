"""A second CPU experiment: rotate the camera, keep an identical path budget."""
from __future__ import annotations

import argparse
import csv
from dataclasses import replace
from hashlib import sha256
import json
from math import cos, radians, sin, tan
from pathlib import Path
import random
import sys
from time import perf_counter_ns

import numpy as np

from .run import WIDTH, HEIGHT, SEEDS
from .spatial import allocate, rmse, variance_score, write_csv

TEST_SEEDS = (11003, 11047, 12077, 12491)
REFERENCES = (1949013, 7627389)
ANGLE = 8.0
METHODS = (
    "uniform", "stale", "projected", "online",
    "uniform-cyclic", "projected-cyclic", "projected-weighted", "selective",
)
ROWS = list(range(HEIGHT))


def unit(vector):
    return vector / np.linalg.norm(vector)


def rotate(scene, degrees):
    fields = scene.payload.split()
    eye, target, up = np.array(fields[:9], dtype=float).reshape(3, 3)
    front = unit(target - eye)
    right = unit(np.cross(front, up))
    top = unit(np.cross(right, front))
    phi = radians(degrees)
    new = eye + cos(phi) * front + sin(phi) * right
    fields[3:9] = [str(float(v)) for v in [*new, *top]]
    payload = " ".join(fields)
    digest = sha256(f"{payload} {scene.mesh.sha256}".encode("ascii")).hexdigest()
    return replace(scene, payload=payload, sha256=digest), float(fields[9])


def reproject(counts, fov, degrees):
    """Project new pixel centers back to the old pinhole camera under pure yaw."""
    phi = radians(degrees)
    y, x = np.indices(counts.shape)
    focal = HEIGHT / (2 * tan(radians(fov) / 2))
    dx, dy = (x + .5 - WIDTH / 2) / focal, (y + .5 - HEIGHT / 2) / focal
    z = cos(phi) - sin(phi) * dx
    u = np.floor(WIDTH / 2 + focal * (sin(phi) + dx * cos(phi)) / z).astype(int)
    v = np.floor(HEIGHT / 2 + focal * dy / z).astype(int)
    seen = (z > 0) & (u >= 0) & (u < WIDTH) & (v >= 0) & (v < HEIGHT)
    scores = np.full_like(counts, 8)
    scores[seen] = counts[v[seen], u[seen]]
    return allocate(scores), float(seen.mean())


def draw(pool, frame, plan, seed, count, depth=3, offset=0, counts=None, schedule='map'):
    from gfxhpc.config import Candidate

    pool.prepare(frame, Candidate("test", count, depth, plan, offset), ROWS, seed)
    if counts is not None:
        worker = pool.active[0][0]
        if counts.shape != (HEIGHT, WIDTH) or counts.dtype != np.uint8:
            raise ValueError("Invalid sample map")
        worker.send(schedule)
        worker.input.write(counts.tobytes())
        worker.input.flush()
        worker.response("OK")
    pool.render(1)
    return np.frombuffer(pool.image(), dtype="<f4").reshape(HEIGHT, WIDTH, 3)


def render_method(pool, frame, plan, seed, method, previous, fov):
    start = perf_counter_ns()
    method, _, schedule = method.partition("-")
    if method in ("online", "selective"):
        a = draw(pool, frame, plan, seed, 2)
        b = draw(pool, frame, plan, seed, 2, offset=2)
        scores = variance_score([a, b])
        if method == "selective":
            k = int(np.ceil(scores.size * .01))
            share = np.sort(scores.ravel())[-k:].sum() / max(scores.sum(), 1e-30)
            counts = allocate(scores) if share >= .8 else np.full_like(previous, 8)
        else:
            counts = allocate(scores)
        extra = counts - 4
        more = draw(pool, frame, plan, seed, 12, offset=4, counts=extra)
        image = ((a + b) * 2 + more * extra[..., None]) / counts[..., None]
    else:
        if method == "uniform":
            counts = np.full_like(previous, 8)
        elif method == "stale":
            counts = previous
        elif method == "projected":
            counts, _ = reproject(previous, fov, ANGLE)
        else:
            raise ValueError(method)
        image = draw(pool, frame, plan, seed, 8, counts=counts, schedule=schedule or 'map')
    elapsed = (perf_counter_ns() - start) / 1e6
    assert int(counts.sum()) == 8 * WIDTH * HEIGHT
    assert np.isfinite(image).all()
    return image, counts, elapsed


def verify_worker(pool, frame, plan, data, name, history, fov):
    from .spatial import read_frames

    with (data / "times.csv").open(newline="") as stream:
        images = read_frames(data, name, list(csv.DictReader(stream)))
    assert np.array_equal(reproject(history, fov, 0)[0], history)
    for method in ("uniform", "stale", "online", "selective"):
        seed = SEEDS[0]
        image, counts, _ = render_method(pool, frame, plan, seed, method, history, fov)
        expected = np.empty_like(image)
        for n in (4, 8, 16):
            expected[counts == n] = images[seed, "grid", n, 0][counts == n]
        np.testing.assert_allclose(image, expected, rtol=2e-6, atol=1e-7)


def collect(project, binary, data, maps, out):
    sys.path[:0] = [str(project), str(project.parent / "hiphpclib" / "src")]
    import gfxhpc.workers as workers
    from experiments.catalog import VIEWS, load_view
    from gfxhpc.config import Frame
    from gfxhpc.rendering import uniform_plan

    workers.binary = lambda backend: binary
    plan = uniform_plan(1, threads=8)
    rng = random.Random(31075)
    out.mkdir(parents=True, exist_ok=False)
    info = dict(angle=ANGLE, seeds=TEST_SEEDS, ref_seeds=REFERENCES, ref_spp=64,
                worker=sha256(binary.read_bytes()).hexdigest(), status="running", scenes={})
    records = []
    with workers.Pool() as pool, np.load(maps, allow_pickle=False) as archive:
        pool.open((plan,))
        for view in VIEWS:
            name = view.name
            scene = load_view(name)
            assert scene.sha256 == archive[name + "_hash"].item()
            old = archive[name]
            rotated, fov = rotate(scene, ANGLE)
            original = Frame("path", scene, WIDTH, HEIGHT)
            verify_worker(pool, original, plan, data, name, old, fov)
            frame = Frame("path", rotated, WIDTH, HEIGHT)
            print(name, "verified", flush=True)
            arrays = {f"ref_{s}": draw(pool, frame, plan, s, 64, depth=6) for s in REFERENCES}
            info["scenes"][name] = dict(scene=rotated.sha256, payload=rotated.payload,
                                         overlap=reproject(old, fov, ANGLE)[1], check=True)
            for seed in TEST_SEEDS:
                order = list(METHODS)
                rng.shuffle(order)
                for pos, method in enumerate(order):
                    image, counts, elapsed = render_method(pool, frame, plan, seed, method, old, fov)
                    key = f"{seed}_{method}"
                    arrays[key] = image
                    arrays[key + "_map"] = counts
                    records.append(dict(view=name, seed=seed, method=method, position=pos,
                                        ms=elapsed, sha256=sha256(image.tobytes()).hexdigest()))
            np.savez_compressed(out / f"{name}.npz", **arrays)
            write_csv(out / "times.csv", records)
            print(name, "done", flush=True)
    info["status"] = "complete"
    (out / "manifest.json").write_text(json.dumps(info, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("project", "binary", "data", "maps", "out"):
        parser.add_argument(argument, type=Path)
    args = parser.parse_args()
    collect(args.project.resolve(), args.binary.resolve(), args.data, args.maps, args.out)
