"""Build two views from one frozen Subway model. Never substitute sample geometry."""

from __future__ import annotations

import hashlib
import json
import struct
import tomllib
import zipfile
import zlib
from pathlib import Path

from gfxhpc.scenes import load_scene

CAMERAS = ("Platform", "Train")
CACHE = "../cache/subway.bin"
R46_MODEL = "source/Metro.fbx"
R46_SIZE = 46_435_084
R46_SHA256 = "228a7dc533bd1ba0037f6d3a6c38a8346018b0ae7e1972d08b745f1f1837e100"


def extract_r46(archive: Path, staging: Path) -> Path:
    """Read only the known Metro FBX into private staging. Never extract member paths."""
    target = staging / "Metro.fbx"
    digest = hashlib.sha256()
    size = 0
    try:
        with zipfile.ZipFile(archive) as package:
            matches = [item for item in package.infolist() if item.orig_filename == R46_MODEL]
            if len(matches) != 1 or matches[0].file_size != R46_SIZE:
                raise ValueError(f"Expected one {R46_MODEL} of {R46_SIZE} bytes in R46 ZIP")
            entry = matches[0]
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError("Unsupported R46 ZIP compression")
            if entry.flag_bits & 1:
                raise ValueError("Encrypted R46 ZIP not supported")
            with package.open(entry) as source, target.open("xb") as output:
                while block := source.read(1024 * 1024):
                    size += len(block)
                    if size > R46_SIZE:
                        raise ValueError("Oversized R46 mesh")
                    digest.update(block)
                    output.write(block)
    except (zipfile.BadZipFile, zlib.error, EOFError) as error:
        raise ValueError("Could not read the R46 ZIP") from error

    if size != R46_SIZE or digest.hexdigest() != R46_SHA256:
        raise ValueError("R46 mesh SHA-256 mismatch")
    return target


def calibration_file(root: Path, metadata: dict, manual: Path | None) -> Path | None:
    if manual is not None or metadata["source_sha256"] != R46_SHA256:
        return manual
    if metadata["scale"] != 1.0:
        raise ValueError("R46 cameras require --scale 1 or an explicit --views file")
    return root / "scenes" / "benchmarks" / "subway-r46.json"


def view_path(assets: Path, camera: str) -> Path:
    return assets / "views" / f"subway-{camera.lower()}.toml"


def named_camera(cameras: list[dict], name: str) -> dict:
    matches = [
        entry for entry in cameras if entry.get("name", "").strip().casefold() == name.casefold()
    ]
    if len(matches) != 1:
        raise ValueError(f"Expected one perspective camera named {name}. Supply --views FILE.json.")
    return {key: value for key, value in matches[0].items() if key != "name"}


def _table(header: str, values: dict, keys: tuple[str, ...]) -> list[str]:
    if not isinstance(values, dict) or set(values).difference(keys):
        raise ValueError(f"Invalid {header}. Allowed keys: {', '.join(keys)}")
    rows = ["", header]
    for key in keys:
        if key in values:
            rows.append(f"{key} = {json.dumps(values[key], allow_nan=False)}")
    return rows


def _view(camera: dict, lights: list[dict], environment: dict) -> bytes:
    lines = [f'cache = "{CACHE}"']
    lines.extend(_table("[camera]", camera, ("eye", "target", "up", "fov")))
    if environment:
        lines.extend(_table("[environment]", environment, ("horizon", "zenith")))
    for point in lights:
        lines.extend(_table("[[lights]]", point, ("position", "intensity")))
    return ("\n".join(lines) + "\n").encode()


def _unique_keys(items: list[tuple]) -> dict:
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate calibration key {key}")
        result[key] = value
    return result


def write_views(assets: Path, metadata: dict, calibration: Path | None) -> None:
    """Generate the pair in a staging directory. Optional JSON uses final Y-up coordinates."""
    options = {}
    if calibration:
        raw = calibration.read_bytes()
        options = json.loads(raw, object_pairs_hook=_unique_keys)
        allowed = {*CAMERAS, "lights", "environment"}
        if not isinstance(options, dict) or options.keys() - allowed:
            raise ValueError("Expected Platform, Train, lights and/or environment in --views")
        if len(options.keys() & set(CAMERAS)) == 1:
            raise ValueError("Supply both Platform and Train or neither")
        metadata["calibration_sha256"] = hashlib.sha256(raw).hexdigest()

    lights = options.get("lights", metadata.get("point_lights", []))
    if not isinstance(lights, list) or len(lights) > 8:
        raise ValueError("Specify up to eight point lights in --views. No lights were discarded.")
    environment = options.get("environment", {})
    if not isinstance(environment, dict):
        raise ValueError("Expected an object for environment")

    (assets / "views").mkdir(parents=True, exist_ok=True)
    metadata["view_sha256"] = {}
    for name in CAMERAS:
        camera = options[name] if name in options else named_camera(metadata["cameras"], name)
        content = _view(camera, lights, environment)
        view_path(assets, name).write_bytes(content)
        metadata["view_sha256"][name] = hashlib.sha256(content).hexdigest()

    if not lights:
        print("No point lights. Inspect both images for dark interiors or use --views FILE.json.")


def verify(assets: Path) -> None:
    """Check both view files, mesh integrity and the effective float32 cameras."""
    info = assets / "cache" / "subway.bin.json"
    if not info.is_file():
        raise ValueError(
            "Provide a licensed 3D export: python tools/prepare.py subway --input PATH"
        )
    metadata = json.loads(info.read_bytes())
    if not isinstance(metadata, dict) or metadata.get("preset") != "subway":
        raise ValueError("Invalid Subway cache metadata")
    digests = metadata.get("view_sha256")
    if not isinstance(digests, dict) or digests.keys() != set(CAMERAS):
        raise ValueError("Subway needs exactly two verified views. Reimport using --force.")

    positions = set()
    settings = []
    for name in CAMERAS:
        path = view_path(assets, name)
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digests[name]:
            raise ValueError(f"Changed Subway view {name}. Reimport using --force.")
        view = tomllib.loads(raw.decode("utf-8"))
        if view.get("cache") != CACHE:
            raise ValueError("Both views must reference the shared Subway mesh")
        scene = load_scene(path)
        verified_mesh = scene.mesh and scene.mesh.sha256 == metadata.get("sha256")
        if not verified_mesh or scene.triangle_count != metadata.get("triangles"):
            raise ValueError("Subway mesh differs from the recorded conversion")
        camera = view.pop("camera")
        positions.add(struct.unpack("<3f", struct.pack("<3f", *camera["eye"])))
        settings.append(view)

    if len(positions) != 2:
        raise ValueError("Platform and Train need distinct eye positions")
    if settings[0] != settings[1]:
        raise ValueError("Use the same environment and point lights in both views")
