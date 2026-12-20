"""Install one graphics workload or the complete set of public downloads."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .fetch import SOURCES, fetch
else:
    from fetch import SOURCES, fetch

ROOT = Path(__file__).resolve().parents[1]
ASSETS = Path(os.environ.get("GFXHPC_ASSETS", ROOT / "assets")).resolve()
CONVERTER = Path(__file__).with_name("blender_mesh.py").resolve()


def checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare(preset: str, args: argparse.Namespace) -> None:
    if preset == "subway":
        if not __package__:
            sys.path.insert(0, str(ROOT))
        from tools import subway

        if not args.input:
            subway.verify(ASSETS)
            print("Verified Subway geometry, Platform and Train")
            return
    cache = ASSETS / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / f"{preset}.bin"
    sidecar = target.with_suffix(".bin.json")
    if target.exists() and sidecar.is_file() and not args.force:
        metadata = json.loads(sidecar.read_text(encoding="utf-8"))
        if args.input or metadata["material"] != args.material or metadata["scale"] != args.scale:
            raise ValueError(f"{preset} exists. Use --force to replace with new settings.")
        if metadata.get("sha256") != checksum(target):
            raise ValueError(f"Unverified or changed cache for {preset}. Rebuild with --force.")
        print(f"Verified {target}")
        return
    if (target.exists() or sidecar.exists()) and not args.force:
        raise ValueError(f"Incomplete cache for {preset}. Rebuild with --force.")

    blender = shutil.which(args.blender)
    if not blender:
        raise ValueError("Blender not found. Use --blender PATH to select the executable.")
    source = args.input.resolve() if args.input else fetch(preset, ASSETS / "raw")
    if not source.is_file():
        raise ValueError(f"No such model: {source}")
    if source == target or source == sidecar:
        raise ValueError("The model must not be a cache output")

    with TemporaryDirectory(dir=cache) as temp:
        staging = Path(temp)
        if preset == "subway" and source.suffix.lower() == ".zip":
            source = subway.extract_r46(source, staging)
        output = staging / "cache" / target.name
        output.parent.mkdir()
        command = [
            blender,
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "--python",
            str(CONVERTER),
            "--",
            str(source),
            str(output),
            "--material",
            args.material,
            "--scale",
            str(args.scale),
        ]
        if preset == "subway":
            command.append("--capture-lights")
        start = time.perf_counter()
        subprocess.run(command, check=True)
        conversion_s = time.perf_counter() - start
        info = output.with_suffix(".bin.json")
        metadata = json.loads(info.read_text(encoding="utf-8"))
        if output.stat().st_size != metadata["triangles"] * 60:
            raise ValueError("Incomplete mesh conversion")
        metadata.update(
            sha256=checksum(output),
            source_sha256=checksum(source),
            converter_sha256=checksum(CONVERTER),
            preset=preset,
            conversion_s=conversion_s,
            origin="local" if args.input else "catalog",
        )
        if preset == "subway":
            calibration = subway.calibration_file(ROOT, metadata, args.views)
            subway.write_views(staging, metadata, calibration)
        info.write_text(json.dumps(metadata, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        if preset == "subway":
            subway.verify(staging)
            (ASSETS / "views").mkdir(exist_ok=True)
            for name in subway.CAMERAS:
                subway.view_path(staging, name).replace(subway.view_path(ASSETS, name))
        output.replace(target)
        info.replace(sidecar)
        print(f"{preset}: {metadata['triangles']:,} triangles in {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("preset", choices=[*SOURCES, "subway", "all"])
    parser.add_argument("--blender", default="blender")
    parser.add_argument("--material", choices=["neutral", "diffuse"], default="neutral")
    parser.add_argument("--input", type=Path, help="Local model or original Subway R46 ZIP")
    parser.add_argument("--views", type=Path, help="Subway camera and lighting JSON")
    parser.add_argument("--force", action="store_true", help="Replace an existing cache")
    parser.add_argument("--scale", type=float, default=1.0)
    args = parser.parse_args()
    if args.views and (args.preset != "subway" or not args.input):
        parser.error("--views applies to subway --input PATH only")
    if args.input and args.preset == "all":
        parser.error("--input applies to a single preset")
    presets = list(SOURCES) if args.preset == "all" else [args.preset]
    for preset in presets:
        try:
            prepare(preset, args)
        except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
            sys.exit(f"{preset}: {error}")


if __name__ == "__main__":
    main()
