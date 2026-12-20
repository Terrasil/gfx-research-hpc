# ShadowPilot

This CPU experiment measures the error and communication cost of Monte Carlo
shadow visibility for a square area light. Two synthetic panels have the same
24 polygonal openings. One panel adds a narrow bar in each opening. An analytic
reference is independently checked using Shapely. The two MPI ranks run on one
host. Timing excludes geometry preparation and distribution. The experiment
does not measure GPU execution, indirect illumination, energy or cluster scaling.

## Reproduction

Use Python 3.11+, NumPy, Shapely 2.x, a C++20 compiler and MPI with development
headers and `mpiexec`. CMake 3.20+ selects C++26 when supported. If CMake is
absent the driver invokes a GCC-compatible `mpicxx` with C++20. Optional
`MPICXX`, `MPIEXEC` and `MPIEXEC_FLAGS` select the compiler, launcher and extra
launcher arguments. The driver supplies the two ranks. On Windows the central driver also supports MSVC x64 with the MS-MPI SDK after a successful compile and link check. No scene files or
`mpi4py` installation are needed.

Run from the root of `gfx-research-hpc`. Choose a new output directory outside
that repository. The native executable is built in a temporary directory.

```sh
python -B -m experiments.pilots.shadows.launch --out ../WYNIKI/ShadowPilot
```

Append `--seeds 2` for a smoke test. The original protocol uses 48 paired seeds,
12 methods, both panels at 96 × 64 pixels and batch limits of 64, 4096 and 16
requests in that order. Each batch produces raw measurements, sample images,
summaries and paired comparisons. Bootstrap intervals use 20,000 resamples.
`check.py` validates the reference, sampled images, request counts and message
sizes before the driver writes the interactive offline report
`ShadowPilot.html`. The separate `packets.csv` models request packing with NumPy
and contains no measured network timings.
