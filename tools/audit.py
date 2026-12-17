"""Audit linear RGB32F images against two independent references, one row at a time."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import struct
from contextlib import ExitStack
from itertools import combinations
from pathlib import Path
from typing import BinaryIO


class _Reader:
    def __init__(self, stream: BinaryIO, width: int, height: int):
        self.stream = stream
        self.row = struct.Struct(f"<{width * 3}f")
        self.digest = hashlib.sha256()
        if os.fstat(stream.fileno()).st_size != self.row.size * height:
            raise ValueError(f"{stream.name}: expected {width} x {height} RGB32F pixels")

    def read(self, y: int) -> tuple[float, ...]:
        data = self.stream.read(self.row.size)
        if len(data) != self.row.size:
            raise ValueError(f"{self.stream.name}: truncated row {y}")
        self.digest.update(data)
        values = self.row.unpack(data)
        if not all(map(math.isfinite, values)):
            raise ValueError(f"{self.stream.name}: non-finite value in row {y}")
        return values


def _squared_distance(left: tuple, right: tuple) -> float:
    return math.fsum((x - y) ** 2 for x, y in zip(left, right, strict=True))


def audit(
    candidate: Path,
    reference_a: Path,
    reference_b: Path,
    *,
    width: int,
    height: int,
    deep: Path | None = None,
    tile: int = 32,
) -> dict:
    """Compare a full frame to the mean of two independently sampled images."""
    for name, value in (("width", width), ("height", height), ("tile", tile)):
        if type(value) is not int or not 1 <= value <= 16384:
            raise ValueError(f"{name} must be an integer in [1, 16384]")

    paths = {"candidate": candidate, "reference_a": reference_a, "reference_b": reference_b}
    if deep is not None:
        paths["deep"] = deep
    if any(path.suffix.lower() != ".rgb32f" for path in paths.values()):
        raise ValueError("Expected uncompressed linear .rgb32f files")

    frame_error = pair_error = depth_error = 0.0
    worst = None
    with ExitStack() as stack:
        readers = {
            name: _Reader(stack.enter_context(path.open("rb")), width, height)
            for name, path in paths.items()
        }
        for top in range(0, height, tile):
            rows = min(tile, height - top)
            columns = range(0, width, tile)
            tile_errors = [0.0] * len(columns)
            for y in range(top, top + rows):
                c = readers["candidate"].read(y)
                a = readers["reference_a"].read(y)
                b = readers["reference_b"].read(y)
                pair_error += _squared_distance(a, b)
                if deep is not None:
                    depth_error += _squared_distance(a, readers["deep"].read(y))
                errors = [
                    (sample - (u + v) * 0.5) ** 2 for sample, u, v in zip(c, a, b, strict=True)
                ]
                frame_error += math.fsum(errors)
                for i, x in enumerate(columns):
                    tile_errors[i] += math.fsum(errors[3 * x : 3 * (x + tile)])

            for x, error in zip(columns, tile_errors, strict=True):
                cols = min(tile, width - x)
                local_rmse = math.sqrt(error / (3 * cols * rows))
                if worst is None or local_rmse > worst["rmse"]:
                    worst = dict(x=x, y=top, width=cols, height=rows, rmse=local_rmse)

    hashes = {name: reader.digest.hexdigest() for name, reader in readers.items()}
    for first, second in combinations(hashes, 2):
        if hashes[first] == hashes[second]:
            raise ValueError(f"Duplicate image data for {first} and {second}")

    count = 3 * width * height
    pair_rmse = math.sqrt(pair_error / count)
    return {
        "width": width,
        "height": height,
        "tile": tile,
        "rmse": math.sqrt(frame_error / count),
        "worst_tile": worst,
        "reference_pair_rmse": pair_rmse,
        "reference_noise_rmse": pair_rmse / 2,
        "depth_shift_rmse": math.sqrt(depth_error / count) if deep is not None else None,
        "sha256": hashes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("reference_a", type=Path)
    parser.add_argument("reference_b", type=Path)
    parser.add_argument(
        "--deep", type=Path, help="Higher path depth with seed and sample count of A"
    )
    parser.add_argument("--width", type=int, required=True)
    parser.add_argument("--height", type=int, required=True)
    parser.add_argument("--tile", type=int, default=32)
    parser.add_argument("--out", type=Path, help="New JSON file, otherwise print to stdout")
    args = vars(parser.parse_args())
    output = args.pop("out")
    try:
        text = json.dumps(audit(**args), indent=2, allow_nan=False)
        if output is None:
            print(text)
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("x", encoding="utf-8") as file:
                file.write(text + "\n")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
