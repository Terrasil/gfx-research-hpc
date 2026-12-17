"""MPI launcher and Python API. Only the coordinator executes the user callback."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable

from hiphpclib.mpi import launch as dispatch

from .cli import main
from .cluster import MpiSession


def launch(coordinator: Callable[[MpiSession], int | None]) -> int:
    return dispatch(coordinator, session_type=MpiSession)


if __name__ == "__main__":
    try:
        sys.exit(launch(main))
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"GFX Research HPC: {error}")
