# GFX Research HPC

A research framework for parallel rendering on CPU, HIP and CUDA. The project
owns the algorithms, experimental protocols, measurement and validation.
HIPHPCLib 0.4 provides process management, task execution, MPI communication
and the native GPU runtime interface. It can be installed independently.

## Source layout

| Directory | Contents |
| --- | --- |
| `native/` | C++17 rendering kernels, worker protocol and native tests |
| `gfxhpc/` | Rendering, partitioning, energy measurement, calibration, optimization, Pareto analysis and reports |
| `experiments/` | CPU pilot, sampling policies, visibility probes, replay, scaling, terrain and data validation |
| `configs/` and `scenes/` | Experiment settings and scene descriptions |
| `tests/` | Unit and integration tests, including the interface to the runtime and MPI |
| `tools/` | Asset conversion, verification and data audits |

## Development

Use Python 3.11 or later and a C++17 compiler. From the repository root,
install the adjacent HIPHPCLib project in your virtual environment.

```sh
python -m pip install ../hiphpclib
python -m gfxhpc --help
python -m gfxhpc test
```

With MPI and mpi4py installed, you can run the optional integration tests.

```sh
python tests/mpi_tasks.py
python tests/mpi_smoke.py
python tests/mpi_terrain.py
```

The terrain experiment needs NumPy. GPU workers require the matching HIP
or CUDA compiler and hardware.

## Separate run directory

For the packaged CPU pilot, put the two source trees and `run` next to one
another. The launchers in `run` import both repositories directly. They
configure `GFXHPC_ASSETS` and `GFXHPC_BUILD_DIR` and keep logs and results
outside both repositories. Use `TESTY.cmd` for local tests and `START.cmd`
for measurements. On Linux, run `python3 -B start.py --tests` and
`python3 -B start.py` from the run directory.
