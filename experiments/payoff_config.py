"""Presets for the cost-of-tuning study. No scene selection based on availability."""

from __future__ import annotations

import argparse
import math
import os
from dataclasses import dataclass, replace
from pathlib import Path

from gfxhpc.config import ALGORITHMS, SCENES, checked_int

from .catalog import NAMES

AUDIT_SEEDS = (2246830357, 3266481483)
WARMUP_SEED = 21713131


@dataclass(frozen=True)
class Study:
    profile: str
    views: tuple[str, ...]
    seeds: tuple[int, ...]
    repeats: int
    width: int
    height: int
    limit: float
    fixed_spp: int
    audit_spp: int
    algorithm: str = "path"
    depth: int = 3
    audit_depth: int = 6
    pilot_spp: int = 4
    max_spp: int = 32
    order_seed: int = 52421

    @property
    def methods(self) -> tuple[str, ...]:
        choices = tuple(f"fixed-{2**k}" for k in range(1, self.max_spp.bit_length()))
        return (*choices, "restart", "reuse", "adaptive")

    @property
    def baseline(self) -> str:
        return f"fixed-{self.fixed_spp}"

    def validate(self) -> None:
        checked_int(self.width, "width", 16384)
        checked_int(self.height, "height", 16384)
        checked_int(self.repeats, "repeats", 10000)
        if not math.isfinite(self.limit) or self.limit <= 0:
            raise ValueError("RMSE threshold must be finite and positive")
        if not self.views or len(set(self.views)) != len(self.views):
            raise ValueError("Choose distinct views")
        if not self.seeds or len(set(self.seeds)) != len(self.seeds):
            raise ValueError("Choose distinct trial seeds")
        for seed in self.seeds:
            checked_int(seed, "seed", 2**32 - 1, 0)
            if seed in (*AUDIT_SEEDS, WARMUP_SEED):
                raise ValueError("Trial seed overlaps a reference or warm-up seed")
        ceiling = 1 if self.algorithm == "ao" else 64
        checked_int(self.depth, "depth", ceiling)
        checked_int(self.audit_depth, "audit depth", ceiling, self.depth)
        for n in (self.fixed_spp, self.pilot_spp, self.max_spp):
            checked_int(n, "sample count", 524288, 2)
            if n & (n - 1) or n > self.max_spp:
                raise ValueError("Choose powers of two from 2 through max-spp")
        checked_int(self.audit_spp, "samples per audit image", 1048576, self.max_spp + 1)


PRESETS = {
    "quick": Study("quick", ("cluster", "corridor"), (514, 515, 516, 517, 518), 3,
                   160, 90, 0.065, 16, 128),
    "scenes": Study("scenes", NAMES, (514, 515, 516), 3, 64, 36, 0.14, 8, 64),
}


def arguments(argv: list[str] | None = None) -> tuple[Study, argparse.Namespace]:
    parser = argparse.ArgumentParser(description="Measure the cost of choosing samples per pixel")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--profile", choices=PRESETS, default="quick")
    parser.add_argument("--views", nargs="+", choices=(*SCENES, *NAMES))
    parser.add_argument("--seeds", nargs="+", type=int)
    parser.add_argument("--limit", type=float, help="RMSE threshold in linear RGB")
    parser.add_argument("--algorithm", choices=ALGORITHMS, default="path")
    for option in ("repeats", "width", "height", "depth", "audit-depth", "fixed-spp",
                   "pilot-spp", "max-spp", "audit-spp", "order-seed"):
        parser.add_argument(f"--{option}", type=int)
    parser.add_argument("--mpi", action="store_true")
    parser.add_argument("--backend", choices=("cpu", "amd", "cuda", "nvidia"))
    parser.add_argument("--threads", type=int)
    parser.add_argument("--block", type=int)
    parser.add_argument("--index", type=int)
    parser.add_argument("--device-config", type=Path, help="Use a TOML device plan and meters")
    parser.add_argument("--plan", help="Exact name of a plan from --device-config")
    parser.add_argument("--energy-source", action="append", default=[])
    parser.add_argument("--require-energy", action="store_true")
    parser.add_argument("--save-linear", action="store_true", help="Save RGB32F frames for audit")
    args = parser.parse_args(argv)
    if (args.device_config is None) != (args.plan is None):
        parser.error("Use --device-config and --plan together")
    if args.device_config:
        if any(x is not None for x in (args.backend, args.index, args.block, args.threads)):
            parser.error("Device options are already defined by the TOML plan")
        if args.energy_source:
            parser.error("Define energy sources in the TOML file when using --device-config")
    else:
        args.backend = args.backend or "cpu"
        if args.backend == "cpu" and args.threads is None:
            args.threads = min(8, max(1, (os.cpu_count() or 2) // 2))
    preset = PRESETS[args.profile]
    if args.algorithm == "ao":
        preset = replace(preset, depth=1, audit_depth=1)
    overrides = {}
    for key, value in vars(args).items():
        if key in Study.__dataclass_fields__ and value is not None:
            overrides[key] = tuple(value) if key in {"views", "seeds"} else value
    study = replace(preset, **overrides)
    study.validate()
    return study, args
