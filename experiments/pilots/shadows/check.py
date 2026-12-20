"""Cross-check saved runs and recompute the reference with GEOS via Shapely."""

import csv
import math
import sys
from pathlib import Path

import numpy as np
from shapely import Polygon, area, box, intersection

from summarize import METHODS, SCENES


def reference(has_bars):
    out = np.empty((64, 96))
    y, x = np.mgrid[0:16, 0:16]
    x, y = (x + 0.5) / 16 - 0.5, (y + 0.5) / 16 - 0.5
    footprint = box(x - 0.125, y - 0.125, x + 0.125, y + 0.125)
    phi = np.arange(32) * 2 * np.pi / 32
    for k in range(24):
        r = (
            0.3
            + 0.024 * np.sin(3 * phi + 0.45 * k)
            + 0.010 * np.cos(7 * phi - 1.1 * k)
            + 0.004 * np.sin(11 * phi + 0.39 * k)
        )
        aperture = Polygon(np.c_[r * np.cos(phi), r * np.sin(phi)])
        if has_bars:
            bar = box(-0.035, -0.2, 0.035, 0.2)
            assert aperture.contains(bar)
            aperture = aperture.difference(bar)
        j, i = divmod(k, 6)
        out[16 * j : 16 * (j + 1), 16 * i : 16 * (i + 1)] = (
            area(intersection(footprint, aperture)) / 0.0625
        )
    return out


def main():
    gold = {"panel": reference(False), "bars": reference(True)}
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "results")
    base = None
    samples = {}
    max_rounding = 0
    for size in (64, 4096, 16):
        path = root / f"batch{size}"
        with (path / "raw.csv").open() as f:
            entries = list(csv.DictReader(f))
        checked = {}
        for r in entries:
            key = r["scene"], r["seed"], r["method"]
            assert key not in checked
            count = int(r["requests"])
            assert int(r["bytes"]) == 9 * count
            training = 4096 if r["method"] == "pilot" else 0
            expected_messages = (
                2 * (math.ceil(training / size) + math.ceil((count - training) / size))
                + 1
                if count
                else 0
            )
            assert expected_messages == int(r["messages"])
            if r["method"].startswith("full"):
                assert count == 96 * 64 * int(r["spp"])
            checked[key] = {k: v for k, v in r.items() if k not in ("ms", "messages")}
        seeds = {row["seed"] for row in entries}
        assert seeds == set(map(str, range(1, len(seeds) + 1)))
        assert checked.keys() == {
            (sc, sd, m) for sc in SCENES for sd in seeds for m in METHODS
        }
        if base is None:
            base = checked
        assert base.keys() == checked.keys()
        for key, row in checked.items():
            for field, value in row.items():
                prev = base[key][field]
                if field in ("mse", "bias", "delta_mse", "delta_bias", "min", "max"):
                    # The time at which corrections get added varies with buffer size.
                    delta = abs(float(value) - float(prev))
                    assert delta < 1e-12
                    max_rounding = max(max_rounding, delta)
                else:
                    assert prev == value
        for scene, truth in gold.items():
            arrays = {
                f.stem[len(scene) + 1 :]: np.loadtxt(f, delimiter=",")
                for f in path.glob(scene + "_*.csv")
            }
            diff = np.max(abs(arrays["reference"] - truth))
            assert diff < 1e-12
            assert set(arrays) == set(METHODS) | {"reference"}
            for method in ("local64", "localBounds64", "bounds64"):
                assert np.array_equal(arrays[method], arrays["full64"])
            assert np.array_equal(arrays["bounds36"], arrays["full36"])
            if scene == "panel":
                assert np.array_equal(arrays["edge"], arrays["full64"])
            for method, img in arrays.items():
                assert img.shape == truth.shape
                d = np.max(abs(samples.setdefault((scene, method), img) - img))
                assert d < 1e-12
                max_rounding = max(max_rounding, d)
                if method == "reference":
                    continue
                mse = float(checked[scene, "1", method]["mse"])
                assert abs(mse - np.mean((img - truth) ** 2)) < 1e-12
            print(f"Batch {size:4d}, {scene:5s} | reference max difference {diff:.2g}")
    print(
        f"Max absolute difference in saved images and error metrics across batches {max_rounding:.2g}"
    )
    print(
        f"Validated {3 * len(base)} rows, sample images, requests, message counts and payload accounting."
    )


if __name__ == "__main__":
    main()
