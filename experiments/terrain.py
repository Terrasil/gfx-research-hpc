"""Conservative thermal erosion on a height field, locally or with MPI row halos."""

from __future__ import annotations

import argparse
import json
import math
import socket
import time
from pathlib import Path

try:
    import numpy as np
except ImportError as exc:
    raise SystemExit("Install NumPy with python -m pip install numpy") from exc


def row_layout(height: int, size: int) -> tuple[list[int], list[int]]:
    """Return row counts and global starting rows, including uneven partitions."""
    if not 1 <= size <= height:
        raise ValueError("Each rank needs at least one row")
    count, remainder = divmod(height, size)
    rows = [count + int(i < remainder) for i in range(size)]
    offsets = [i * count + min(i, remainder) for i in range(size)]
    return rows, offsets


def generated(rows: int, width: int, first: int, seed: int, dtype: np.dtype) -> np.ndarray:
    """Generate the same global terrain for every partition of its rows."""
    stream = np.random.PCG64(seed)
    # Generator.random in float64 consumes one PCG64 draw per cell.
    stream.advance(first * width)
    terrain = np.random.Generator(stream).random((rows, width))
    terrain *= 0.25
    x = np.arange(width, dtype=np.float64)
    y = np.arange(first, first + rows, dtype=np.float64)
    terrain += np.cos(x * 0.04)
    terrain += (2.5 + np.sin(y * 0.07))[:, None]
    return terrain.astype(dtype, copy=False)


def flux(drop: np.ndarray, threshold: float, rate: float) -> np.ndarray:
    """Signed transfer along an edge. Heights within the threshold stay unchanged."""
    excess = drop - np.clip(drop, -threshold, threshold)
    return rate * excess


def step(padded: np.ndarray, threshold: float, rate: float) -> None:
    """Update owned rows simultaneously from the previous step, including both halos."""
    owned = padded[1:-1]
    vertical = flux(padded[:-1] - padded[1:], threshold, rate)
    horizontal = flux(owned[:, :-1] - owned[:, 1:], threshold, rate)
    # Use the same addition order on both sides of any MPI partition.
    owned += vertical[:-1]
    owned -= vertical[1:]
    owned[:, 1:] += horizontal
    owned[:, :-1] -= horizontal


def exchange(padded: np.ndarray, comm, mpi) -> None:
    """Copy the adjacent owned row at a closed edge and exchange other edges."""
    rank = comm.rank if comm is not None else 0
    size = comm.size if comm is not None else 1
    if rank == 0:
        padded[0] = padded[1]
    if rank == size - 1:
        padded[-1] = padded[-2]
    if size == 1:
        return

    north = rank - 1 if rank else mpi.PROC_NULL
    south = rank + 1 if rank + 1 < size else mpi.PROC_NULL
    comm.Sendrecv(padded[1], north, 10, padded[-1], south, 10)
    comm.Sendrecv(padded[-2], south, 11, padded[0], north, 11)


def load_heights(path: Path, dtype: np.dtype) -> np.ndarray:
    if path.suffix.lower() != ".npy":
        raise ValueError("Expected a .npy height field")
    data = np.load(path, allow_pickle=False, mmap_mode="r")
    if isinstance(data, np.lib.npyio.NpzFile):
        data.close()
        raise ValueError("Expected a single .npy field, received an archive")
    if data.ndim != 2 or not data.size or data.dtype.kind not in "iuf":
        raise ValueError("Expected a non-empty 2D real array")
    field = np.ascontiguousarray(data, dtype=dtype)
    if not np.isfinite(field).all():
        raise ValueError("Heights must be finite in the chosen precision")
    return field


def distribute(args, comm, mpi):
    rank = comm.rank if comm is not None else 0
    size = comm.size if comm is not None else 1
    dtype = np.dtype(args.dtype)
    height, width = args.height, args.width
    source = None
    if args.input:
        # Propagate I/O failures before any rank enters Scatterv.
        error = None
        if rank == 0:
            try:
                source = load_heights(args.input, dtype)
                height, width = source.shape
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
        if comm is not None:
            height, width, error = comm.bcast((height, width, error), root=0)
        if error is not None:
            raise ValueError(error)
    rows, offsets = row_layout(height, size)
    counts = [width * count for count in rows]
    starts = [width * offset for offset in offsets]
    if size > 1 and (args.input or args.save or args.reference):
        if width * height > 2**31 - 1 and mpi.Get_version()[0] < 4:
            raise ValueError("Use MPI-4 for large Scatterv or Gatherv counts")
    if source is not None and size == 1:
        local = source
    elif args.input:
        local = np.empty((rows[rank], width), dtype=dtype)
        mpi_type = mpi.FLOAT if dtype.itemsize == 4 else mpi.DOUBLE
        buffer = [source, counts, starts, mpi_type] if rank == 0 else None
        comm.Scatterv(buffer, local, root=0)
    else:
        local = generated(rows[rank], width, offsets[rank], args.seed, dtype)
    return local, counts, starts


def evaluate_output(args, comm, mpi, owned, counts, starts) -> dict:
    if not (args.save or args.reference):
        return {}
    result = owned
    if comm is not None and comm.size > 1:
        destination = None
        if comm.rank == 0:
            height = sum(counts) // owned.shape[1]
            result = np.empty((height, owned.shape[1]), dtype=owned.dtype)
            mpi_type = mpi.FLOAT if owned.itemsize == 4 else mpi.DOUBLE
            destination = [result, counts, starts, mpi_type]
        comm.Gatherv(owned, destination, root=0)
        if comm.rank:
            return {}

    metrics = {}
    if args.reference:
        reference = load_heights(args.reference, np.dtype("float64"))
        if result.shape != reference.shape:
            raise ValueError("Reference dimensions differ from the computed field")
        error = result - reference
        metrics["rmse"] = float(np.sqrt(np.mean(error * error)))
        metrics["max_abs_error"] = float(np.max(np.abs(error)))
    if args.save:
        args.save.parent.mkdir(exist_ok=True, parents=True)
        with args.save.open("xb") as target:
            np.save(target, result, allow_pickle=False)
    return metrics


def simulate(args, comm=None, mpi=None) -> dict | None:
    rank = comm.rank if comm is not None else 0
    size = comm.size if comm is not None else 1
    total_start = time.perf_counter()
    local, counts, starts = distribute(args, comm, mpi)
    rows, width = local.shape
    padded = np.empty((rows + 2, width), dtype=local.dtype)
    owned = padded[1:-1]
    owned[:] = local
    initial_sum = float(local.sum(dtype=np.float64))

    for _ in range(args.warmup):
        exchange(padded, comm, mpi)
        step(padded, args.threshold, args.rate)
    owned[:] = local
    del local
    if comm is not None:
        comm.Barrier()

    halo_s = 0.0
    start = time.perf_counter()
    for _ in range(args.steps):
        before = time.perf_counter()
        exchange(padded, comm, mpi)
        halo_s += time.perf_counter() - before
        step(padded, args.threshold, args.rate)
    elapsed = time.perf_counter() - start
    wall_s = comm.allreduce(elapsed, op=mpi.MAX) if comm is not None else elapsed

    stats = {
        "rank": rank,
        "host": socket.gethostname(),
        "rows": rows,
        "loop_s": elapsed,
        "halo_s": halo_s,
        "sum_before": initial_sum,
        "sum_after": float(owned.sum(dtype=np.float64)),
    }
    ranks = comm.gather(stats, root=0) if comm is not None else [stats]
    output = evaluate_output(args, comm, mpi, owned, counts, starts)
    if rank:
        return None

    before_sum = math.fsum(item["sum_before"] for item in ranks)
    after_sum = math.fsum(item["sum_after"] for item in ranks)
    return {
        "numpy": np.__version__,
        "mpi": mpi.Get_library_version().strip("\x00\n ") if mpi is not None else None,
        "width": width,
        "height": sum(counts) // width,
        "input": str(args.input) if args.input else None,
        "seed": args.seed if args.input is None else None,
        "dtype": args.dtype,
        "threshold": args.threshold,
        "rate": args.rate,
        "steps": args.steps,
        "warmup": args.warmup,
        "ranks": ranks,
        "loop_max_s": wall_s,
        "halo_max_s": max(item["halo_s"] for item in ranks),
        "halo_payload_bytes": 2 * (size - 1) * width * owned.itemsize * args.steps,
        "updates_per_s": sum(counts) * args.steps / wall_s,
        "sum_drift": after_sum - before_sum,
        "root_total_s": time.perf_counter() - total_start,
        **output,
    }


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mpi", action="store_true", help="Use MPI.COMM_WORLD")
    parser.add_argument("--input", type=Path, help="Load a real 2D .npy array on rank 0")
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--seed", type=int, default=514)
    parser.add_argument("--dtype", choices=("float32", "float64"), default="float64")
    parser.add_argument("--steps", type=int, default=50)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--threshold", type=float, default=0.05)
    parser.add_argument("--rate", type=float, default=0.2)
    parser.add_argument("--save", type=Path, help="Save a new .npy result on rank 0")
    parser.add_argument("--reference", type=Path, help="Compute errors against a .npy reference")
    args = parser.parse_args()
    if args.input and (args.height is not None or args.width is not None):
        parser.error("--input sets its own width and height")
    args.width = 512 if args.width is None else args.width
    args.height = 512 if args.height is None else args.height
    if min(args.width, args.height, args.steps) < 1 or min(args.seed, args.warmup) < 0:
        parser.error("Use positive dimensions and steps, nonnegative seed and warmup")
    if not 0 < args.rate <= 0.25 or not 0 <= args.threshold <= np.finfo(args.dtype).max:
        parser.error("Use rate in (0, 0.25] and a finite nonnegative threshold")
    if args.save and args.save.suffix.lower() != ".npy":
        parser.error("--save expects a .npy path")
    return args


def main() -> None:
    args = arguments()
    comm = None
    mpi = None
    if args.mpi:
        try:
            from mpi4py import MPI
        except (ImportError, RuntimeError) as exc:
            raise SystemExit("Install MPI and mpi4py to use --mpi") from exc

        comm = MPI.COMM_WORLD
        mpi = MPI
    else:
        from hiphpclib.launch_guard import prevent_parallel_writers

        prevent_parallel_writers()

    try:
        result = simulate(args, comm, mpi)
        if result is not None:
            print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, EOFError) as exc:
        if comm is None or comm.rank == 0:
            raise SystemExit(f"Terrain: {exc}") from exc
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
