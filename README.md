# GFX Research HPC

The research appendix contains rendering algorithms, study protocols, tests, validation and analysis. HIPHPCLib 0.4.0 supplies the general execution environment. Windows shortcuts are optional. The research project has no dependency on a launcher directory.

## Reproduction

Place `gfx-research-hpc`, `hiphpclib` and `assets` side by side. Keep the scene licences and credits in `assets/licenses`. Use 64-bit Python 3.11 or later. A C++17 compiler is required for CPU rendering. The launcher can use GCC, an initialized MSVC toolchain or CMake with C++ support. The local visibility probe requires a GCC-compatible C++17 compiler. Install NumPy for terrain tests. No package installation is required for the CPU timing protocol or device inventory.

Run the following commands from the root of `gfx-research-hpc`. On Linux use `python3` if needed.

```sh
python -B research.py list
python -B research.py check-all
python -B research.py tests
python -B research.py hpc02
```

The Python driver resolves both projects relative to its own location. It also works when called by absolute path from another working directory. It does not install software or download models. The default build directory is `../build`. Logs, new measurements and result archives go to `../WYNIKI`. To change these paths set `GFXHPC_ASSETS`, `GFXHPC_BUILD_DIR` or `GFXHPC_RESULTS` before starting Python. Use absolute paths outside the source trees. Keep the full measurement directories, including the linear images, for independent verification.

## Study index

Each command below follows `python -B research.py`. The last column lists optional Windows shortcuts. Every shortcut passes a command to this project. The algorithms, selection rules and run order live here.

| Command | Scope | Windows shortcut |
| --- | --- | --- |
| `list` | Print commands | `GFX.cmd` |
| `check` | Validate the two meshes, camera files and metadata used for local runs | `SPRAWDZ.cmd` |
| `check-all` | Validate five meshes and six named views, then report dependency availability | `KOMPLET.cmd` |
| `tests` | Compile and test the C++ renderer, then discover local Python tests | `TESTY.cmd` |
| `mpi` | MPI tasks, renderer communication and terrain integration | `MPI.cmd` |
| `hpc01` | CPU path tracing, image audit and compact result archive | `START.cmd` |
| `hpc02` | Device inventory and optional per-device HIP AXPY validation | `URZADZENIA.cmd` |
| `transfer` | Evaluate frozen sampling budgets on three shifted cameras | `TRANSFER.cmd` |
| `visibility` | Test shadow query counts on three views and two seeds | `WIDOCZNOSC.cmd` |
| `visibility-mpi` | Two-rank shadow visibility on three views | `WIDOCZNOSC-MPI.cmd` |
| `series-a` | Original four-camera CPU study with its own seeds and budgets | `SERIA-A.cmd` |
| `historical` | Repeat series A and the six-view local and MPI visibility experiments, then audit | `HISTORYCZNE.cmd` |
| `sampling` | [Original path-tracing pilot](experiments/pilots/sampling/README.md), including rotation and follow-up checks | `PROBKOWANIE.cmd` |
| `shadows` | [Original synthetic ShadowPilot](experiments/pilots/shadows/README.md), including independent geometry and packet checks | `SHADOWPILOT.cmd` |
| `recount FILE.zip` | Recompute HPC-01 tables from a previous compact archive | `ANALIZA.cmd` with a ZIP argument |
| `audit DIRECTORY` | Validate archived series A images, query counts and MPI measurements in a results directory | `AUDYT.cmd` with a directory argument |

## Combined runs

* `start` runs the local test suite followed by HPC-01. Use `URUCHOM.cmd` on Windows.
* `local` runs tests, device diagnostics, HPC-01, transfer and both local visibility seeds. Use `LOKALNE.cmd`.
* `all` runs the local and MPI tests, device diagnostics, both path-tracing series, transfer, visibility on three and six views, and both original pilots. Use `WSZYSTKIE.cmd`. It requires the full dataset. Each run starts in a new `../WYNIKI/ALL-<timestamp>` directory. No previous results are read. The sampling study still uses its fixed calibration inputs from the repository. The historical CPU study and its image audit run even when MPI is unavailable.

The driver checks optional dependencies before starting. Missing launchers, compiler support or Python packages produce a `SKIPPED` entry for the affected stages. An error in a stage is recorded as `FAILED`. The driver continues independent work unless the local validation suite fails. Compilation errors or a failed dataset check stop the experiment before measurements begin.

A running session updates `status.json` between stages. The final `PODSUMOWANIE.txt` lists each stage, its status and any reason for omission. The portable `../WYNIKI/ZBIORCZE-<status>-<timestamp>.zip` includes the current session's CSV, JSON and text reports. Logs, images, NumPy arrays and the individual CPU ZIP remain in the session directory. Keep that directory for an independent image audit. The compact ZIP is suitable for analysis of the reported measurements.

| Archive status | Exit code | Meaning |
| --- | --- | --- |
| `KOMPLETNY` | 0 | All requested stages finished |
| `CZESCIOWY` | 3 | One or more stages were unavailable and none failed |
| `BLAD` | 1 | At least one stage failed. Read the log before using results |

Use `MPI.cmd` to test MPI independently. Its explicit request for MPI requires a working launcher and Python bindings. The Python and C++ MPI stages have independent dependency checks. Single-study commands keep their original result paths.

Run one measurement sequence at a time on an idle machine. Avoid sharing the build directory between simultaneous launches. A completed device inventory can still report unavailable GPU tests. Inspect the result text before classifying a device as available for computation.

## Data and measurement boundaries

* HPC-01 uses three views, four seeds, twelve methods and three timing repetitions. The 432 timings form 144 medians for twelve distinct view and seed combinations. The two independent reference renders per view use 256 samples per pixel each. The audit compares linear RGB against their average at an RMSE threshold of 0.14. A quality failure is a valid observation.
* The compact `WYNIK-CPU-*.zip` includes the manifest, raw CSV, paired CSV, summary CSV and text summary. It excludes pixel buffers. Recounting that ZIP checks internal consistency. Image-level verification occurs during the measurement and needs the retained `linear` directory.
* Series A has four views, eight seeds, eight methods and three repetitions. The transfer study uses three new camera positions, four new seeds, five measured methods and three repetitions. A history strategy selects stored fixed-budget rows. Its reported time excludes training and lookup. Keep replay estimates separate from measured methods.
* HPC-02 lists CPU information and, on Windows, graphics adapters visible to CIM. It queries HIP separately. With an AMD HIP compiler it attempts a small AXPY computation for each device returned by the compiled probe. An integrated adapter may appear in the system list while being unavailable to HIP. An AXPY pass establishes only that computation. HPC-01, transfer and series A render on the CPU. These protocols do not measure simultaneous CPU and GPU rendering or energy.
* Local visibility uses two logical partitions in one CPU process. MPI visibility uses two ranks. Record node placement before making claims about network scalability.

## Additional dependencies and source layout

The MPI test suite needs `mpiexec`, a matching `mpi4py` installation and NumPy. MPI visibility uses a GCC-compatible `mpicxx` or the Windows SDK option below. ShadowPilot additionally needs C++20 and Shapely 2.x. CMake 3.20+ is optional for ShadowPilot. The original sampling pilot requires NumPy. Use `CXX`, `MPICXX`, `MPIEXEC` and `MPIEXEC_FLAGS` for toolchain overrides. GPU device validation is conditional on the installed AMD HIP runtime, compiler and compatible hardware.

### Windows MPI

1. To enable the Windows MPI stages, install both the runtime and SDK from [Microsoft MPI](https://www.microsoft.com/en-us/download/details.aspx?id=105289). Install the MSVC x64 C++ tools for the native studies.
2. Open a new console. Use the same 64-bit Python interpreter as the launcher. See [MPI for Python installation](https://mpi4py.readthedocs.io/en/stable/install.html) for the runtime choices.
3. From the project directory, install the optional Python dependencies and check the environment before a long run.

```powershell
C:\Python313\python.exe -m pip install -r requirements-mpi.txt numpy "shapely>=2,<3"
C:\Python313\python.exe -B research.py check-all
C:\Python313\python.exe -B research.py mpi
```

With no explicit `MPIEXEC`, the driver checks PATH and the MS-MPI bin folder. With no `MPICXX` or `mpicxx`, it checks whether MSVC and the MS-MPI SDK can build and link a small C++ program. Use a configured x64 Native Tools prompt if automatic Visual Studio detection fails. CPU rendering can continue with GCC. The Windows shortcuts `KOMPLET.cmd` and `MPI.cmd` invoke the two checks above.

### Repository

| Directory | Contents |
| --- | --- |
| `native/` | C++ rendering kernels, worker protocol and native tests |
| `gfxhpc/` | Rendering, partitioning, energy measurement, calibration, optimisation, Pareto analysis and reports |
| `experiments/` | Protocols, pilot studies, sampling policies, visibility, replay, scaling, terrain, validation and analysis |
| `configs/` and `scenes/` | Input hashes, experiment settings and benchmark scene descriptions |
| `tests/` | Unit and integration tests, including the interface to the runtime and MPI |
| `tools/` | Build helpers, scene conversion, verification and data audits |

For development, install the sibling library in your virtual environment with `python -m pip install ../hiphpclib`. The lower-level interface is available through `python -m gfxhpc --help`. The reproducible study commands above use the sibling checkout directly.
