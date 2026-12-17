"""Run from the checkout with mpiexec -n 2 python -m examples.mpi_api."""

from pathlib import Path

from gfxhpc import load_config, run, verify
from gfxhpc.cluster import MpiSession
from gfxhpc.mpi import launch


def experiment(session: MpiSession) -> None:
    config = load_config(Path("configs/research/mpi-check.toml"))
    validation = verify(config, session=session)
    if not validation["passed"]:
        raise RuntimeError("The distributed output differs from the CPU reference")

    result = run(config, Path("results/python_api"), session=session)
    feasible = [row for row in result["rows"] if row["feasible"]]
    if feasible:
        best = min(feasible, key=lambda row: row["time_ms"])
        print(f"Fastest feasible plan: {best['plan']} ({best['time_ms']:.3f} ms)")
    else:
        print("No candidate passed the quality threshold.")


if __name__ == "__main__":
    raise SystemExit(launch(experiment))
