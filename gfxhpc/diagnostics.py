"""Inspect only the devices on this host."""

import subprocess

from hiphpclib.energy import discover

from .build import BACKENDS, binary
from .records import machine


def doctor() -> dict:
    workers = {}
    for backend in BACKENDS:
        path = binary(backend)
        if not path.is_file():
            workers[backend] = "not built"
            continue
        try:
            result = subprocess.run(
                [str(path), "--list"], check=False, capture_output=True, timeout=30
            )
            output = result.stdout if result.returncode == 0 else result.stderr
            workers[backend] = output.decode(errors="replace").strip().splitlines()
        except (OSError, subprocess.TimeoutExpired) as error:
            workers[backend] = str(error)
    return {"machine": machine(), "workers": workers, "energy": discover()}
