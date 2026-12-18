# GFX Research HPC

**Multi-objective optimization of parallel rendering on heterogeneous HPC systems**

How should you choose the sample count, path depth, and workload split between CPUs and GPUs so that tuning costs do not outweigh the savings? This project lets you compare the time and energy required to render an image at a given error threshold. You can validate the chosen configuration on a full frame using an independent random seed.

Python manages experiments, measurements, and MPI communication. C++17, HIP, and CUDA implement path tracing and ambient occlusion (AO). A separate library, [HIPHPCLib](https://github.com/Terrasil/hiphpclib), provides shared execution and measurement tools. This project contains the scenes, algorithms, and research hypotheses.

[Getting started](#getting-started) · [Measurements](examples/README.md) · [Research protocol](docs/plan.md) · [Dissertation topic](docs/rozprawa.md) · [Hypotheses and methodology](docs/badania.md) · [Clusters and Slurm](docs/klaster.md)

## Benchmark scenes

| Intel New Sponza | Amazon Bistro Interior |
| --- | --- |
| ![Intel New Sponza](examples/benchmarks/sponza-intel.png) | ![Amazon Bistro Interior](examples/benchmarks/bistro-interior.png) |
| **NVIDIA Emerald Square** | **Amazon Bistro Exterior** |
| ![NVIDIA Emerald Square](examples/benchmarks/emerald-square.png) | ![Amazon Bistro Exterior](examples/benchmarks/bistro-exterior.png) |
| **Subway R46 · Platform** | **Subway R46 · Train interior** |
| ![Platform beside an R46 subway car](examples/benchmarks/subway-platform.png) | ![Interior of an R46 subway car](examples/benchmarks/subway-train.png) |

The project's CPU renderer produced all previews at 384 × 216 pixels with 24 samples per pixel and a maximum path depth of 3. All scenes use the same untextured diffuse material. Only the camera changes between the two [R46 subway views](docs/subway.md). The six views cover four scene families and use five geometry buffers. The [model sources, credits, licenses, and modifications](docs/katalog.md) also apply to these previews.

## Getting started

Place the `hiphpclib` and `gfx-research-hpc` directories side by side. Extract `gfx-hpc-scenes.zip` **into the directory containing `run.py`**. If you already have the previous set of four views, just extract `subway-r46.zip` into the same directory. Scene assets stay outside Git. The [scene catalog](docs/katalog.md) also explains how to convert the original models.

With a Python 3.11 or later environment active and a C++17 compiler available, run the following commands from the project root. On Linux, replace `py` with `python3`.

```powershell
py -m pip install ../hiphpclib
py run.py build cpu
py -m experiments.catalog
py run.py render assets/views/subway-platform.toml --width 384 --height 216 --samples 24 --depth 3 --seed 514 --out results/platform.png
py run.py render assets/views/subway-train.toml --width 384 --height 216 --samples 24 --depth 3 --seed 514 --out results/train.png
```

`experiments.catalog` checks all six views and returns an error if any asset is missing. The default list contains no placeholder models. To set up your own view, see the [scene format and API guide](docs/sceny.md).

## First CPU experiment

```powershell
py run.py test
py -m experiments.measure --seeds 514 515 --out results/smoke
py -m experiments.replay results/smoke --budget-ms 2000 --max-rmse 0.20 --fixed c004 --draws 10 --out results/decisions
py -m experiments.live --view bistro-interior --policy pilot --max-rmse 0.20 --out results/live
```

For a quick check, add `--views subway-platform subway-train --algorithms path` to the `measure` command. Each run requires a new output directory. The [smoke test profile](configs/research/smoke.toml) deliberately uses a resolution of just 48 × 27 pixels. You can replay the configuration decisions from the included results without loading any models or rendering again.

```powershell
py -m experiments.replay examples/pilot --budget-ms 2000 --max-rmse 0.20 --fixed c004 --draws 10 --out results/replay
```

| Module | What it checks |
| --- | --- |
| [measure](experiments/measure.py) | Full frames and selected rows, separate reference images for tuning and auditing, execution time, and optional energy readings |
| [replay](experiments/replay.py) | Configuration selection within a time or energy budget, failures, transfer between tasks, Pareto fronts, and the number of times a plan must be used to recover the cost of the trials |
| [live](experiments/live.py) | A single run from the start of the measurement window through configuration selection and image output, with an option to wait until the deadline |
| [validation](experiments/validation.py) | Comparison of different workload splits against a CPU baseline using identical samples for both full frames and selected rows |
| [scaling](experiments/scaling.py) | Strong scaling, weak scaling by sample count, time spent gathering results, and load imbalance |
| [audit](tools/audit.py) | Full-frame and worst-tile errors, reference image noise, and the change in output when path depth increases |

## Distributed execution

Set up compatible MPI and Python environments on every node, along with the library, device binaries, and scene buffers. The following Open MPI test runs two processes on a single machine.

```bash
python3 -m pip install -r requirements-mpi.txt
mpiexec -n 2 --bind-to none python3 -m experiments.validation --out results/validation
mpiexec -n 2 --bind-to none python3 -m experiments.measure --mpi --profile configs/research/mpi-check.toml --views subway-train --algorithms path --out results/mpi
```

The [CPU profile](configs/research/cluster-cpu.toml) and the [AMD and NVIDIA profile](configs/research/cluster-gpu.toml) provide examples for separate nodes. Both require distinct hosts. See the guides to [running on a cluster](docs/klaster.md), [scaling](docs/skalowanie.md), and [energy measurement](docs/energia.md). A separate [thermal erosion example](docs/teren.md) lets you study boundary data exchange.

## What the results cover

The [examples](examples/README.md) include raw CPU measurements, MPI validation on a single host, and a replay of configuration decisions under a specified budget. If no energy counter is available, the energy reading is `null`. The `measure` and `live` commands with `--require-energy` reject profiles without energy sources. Verify the hardware and energy counter configuration before running experiments on GPUs or across multiple physical nodes.

## Running on AMD, NVIDIA, or both GPUs together

The main example uses the CPU, HIP for AMD, and native CUDA for NVIDIA. Each backend runs in a separate process. All backends share the geometry, camera, material, and integration code. Building the CPU backend requires no GPU SDK.

| Target | Command | Tools |
| --- | --- | --- |
| CPU | `py run.py build cpu` | A C++17 compiler such as MinGW-w64 GCC |
| AMD | `py run.py build amd` | HIP SDK or ROCm with `hipcc` and a supported GPU |
| NVIDIA | `py run.py build cuda` | CUDA Toolkit with `nvcc` and a host compiler it supports |
| NVIDIA via HIP | `python3 run.py build nvidia` | An environment with HIP headers for the NVIDIA platform, HIPCC, and CUDA |

On Windows, run `nvcc` from a developer command prompt configured for a compatible MSVC compiler. You can build the CPU and GPU backends in separate terminals with different PATH settings. Each build writes a separate file to `build/bin`. You can optionally specify `--arch`. For example, use `--arch sm_86` for a matching NVIDIA GPU. For HIP on AMD, use the appropriate `gfx...` identifier. Rebuild the relevant backend after changing drivers or SDKs.

```powershell
py run.py doctor
py run.py verify configs/research/workstation.toml
py run.py calibrate configs/research/workstation.toml
py run.py run configs/research/workstation.toml --strategy pilot --out results/mixed
```

1. Check the device model, index, and PCI address. Each platform numbers its devices independently. If you choose HIP for NVIDIA, replace every occurrence of `backend = "cuda"` with `backend = "nvidia"` in your TOML file.
2. Run `verify` first. The default CPU root mean square error (RMSE) limit is zero. When comparing different architectures, you can specify a tolerance with `--cpu-tolerance` and justify your choice. The `bitwise_match` and `sparse_bitwise_match` fields always report whether the outputs match byte for byte. The default GPU tolerance of 0.001 RMSE is an engineering test parameter. Use `--tolerance` to set your own threshold. Investigate any discrepancies before taking measurements.
3. `calibrate` benchmarks each device separately, selects the fastest of the supplied settings for each device, and suggests integer weights inversely proportional to median execution times. Save these weights in a new plan. Keep the individual device measurements and the equal workload split for comparison. The weights in the file are examples.
4. A mixed run starts only when all specified processes are available. To test configurations with one or two GPUs, select the relevant `[[plans]]` sections and reduce `keep` accordingly. The CPU is still required to render reference images.

The [HIP documentation on platform differences](https://rocm.docs.amd.com/projects/HIP/en/docs-7.0.0/how-to/hip_porting_guide.html) and the [HIP SDK component support matrix for Windows](https://rocm.docs.amd.com/projects/install-on-windows/en/develop/conceptual/component-support.html) can help you choose the right tools. The project invokes HIPCC directly.

## Configuring and measuring graphics experiments

* `[workload]` defines the scene, algorithm, image dimensions, sample counts, bounce limits, and independent reference image. The `scene` field accepts a built-in scene name or a path to a TOML file relative to the experiment file. For `ao`, set the depth to 1.
* `[measurement]` specifies the warm-up before each trial, the number of repetitions, the batch size, the energy sources, and whether to save linear RGB data. Use the `profile` field to describe the current hardware settings. The program does not adjust clock frequencies or power limits.
* `[search]` sets the `max_rmse` threshold, the objectives to minimize, and the cost of the preliminary evaluation. To minimize execution time at a given quality level, use `objectives = ["time_ms"]`. To explore the trade-off between time and energy, use `["time_ms", "energy_j"]`. Add `"rmse"` to distinguish between image quality levels below the error threshold.
* Setting `sources = []` disables energy measurement. Using `energy_j` as an objective without energy counters raises an error. The [energy measurement guide](docs/energia.md) covers configuration for RAPL, NVML, AMD SMI, hwmon, and an external meter.
* Each `[[plans]]` entry contains a name and a list of devices. The `threads` field specifies the number of CPU threads, `block` sets the number of threads per GPU block, and `weight` determines the relative share of image rows assigned to the device.

## Code overview

| File | Purpose |
| --- | --- |
| `tools/prepare.py`, `tools/blender_mesh.py` | Model downloads, conversion, and reproducibility checks |
| `gfxhpc/scenes.py`, `gfxhpc/rendering.py` | Geometry loading and single-frame rendering |
| `native/render/` | [Algorithms and scenes](native/render/README.md), sample generation, and mathematical tests |
| `native/cpu.cpp`, `native/gpu.cu` | CPU thread pool, shared GPU kernel, synchronization, and result transfers |
| `gfxhpc/mpi.py`, `gfxhpc/cluster.py` | MPI entry point, experiment coordination by rank 0, and management of the other ranks |
| `gfxhpc/rank.py`, `gfxhpc/layout.py` | Per-node execution, row assignment, result gathering, and image reconstruction |
| `native/protocol.hpp`, `gfxhpc/workers.py` | Control commands and row partitioning |
| `gfxhpc/config.py`, `gfxhpc/build.py` | TOML configuration and build process |
| `gfxhpc/experiment.py`, `gfxhpc/records.py` | Measurements and complete experiment records |
| `gfxhpc/search.py`, `gfxhpc/compare.py`, `study.py` | Configuration selection, evaluation against a grid search, and runs with multiple random seeds |
| `hiphpclib.energy`, `gfxhpc/calibrate.py`, `gfxhpc/verify.py` | Energy counters, calibration, and consistency checks |
| `gfxhpc/images.py`, `gfxhpc/report.py`, `gfxhpc/report_template.html` | RMSE, sRGB previews, and interactive reports |

Before using the results, read the [metric definitions and limitations](docs/metodyka.md). The [CUDAMPILIB overview](docs/cudampilib.md) compares the supplied repositories and outlines a plan for porting the experiment. GFX Research HPC uses its own implementation and requires MPI only for distributed execution. It does not require the CUDAMPILIB source code.
