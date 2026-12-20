"""Repeat the six-view historical path tracing pilot with a prebuilt CPU worker."""
from __future__ import annotations

import argparse
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--out", type=Path, required=True, help="New external directory")
    parser.add_argument("--cxx", default=os.environ.get("CXX") or "g++")
    args = parser.parse_args()
    from .repeat import replay

    replay(Path(__file__).resolve().parents[3], args.out.resolve(), args.cxx.strip('"'))


if __name__ == "__main__":
    main()
