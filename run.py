"""Local command-line entry point."""

import subprocess
import sys

if sys.version_info < (3, 11):
    sys.exit("Python 3.11 or newer is required.")

from gfxhpc.cli import main

if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"Error: {error}")
