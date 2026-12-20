"""Resolve a TOML scene on the coordinator before sending it to native workers."""

from __future__ import annotations

import hashlib
import math
import os
import struct
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = Path(os.environ.get("GFXHPC_ASSETS", ROOT / "assets")).resolve()


def _asset_path(path: Path) -> Path:
    """Relocate project asset references while preserving user-supplied scene paths."""
    path = path.resolve()
    default = ROOT / "assets"
    if path.is_relative_to(default):
        return ASSETS / path.relative_to(default)
    return path


Vector = tuple[float, float, float]
Triangle = tuple[Vector, Vector, Vector]
MAX_PRIMITIVES = 100_000
ZERO = (0.0, 0.0, 0.0)
FLOAT = struct.Struct("<f")


@dataclass(frozen=True)
class MeshSource:
    location: str
    triangles: int
    sha256: str

    def local_path(self) -> Path:
        # Project-relative paths permit distinct deployment roots on MPI nodes.
        return ROOT / self.location

    @classmethod
    def resolve(cls, path: Path) -> MeshSource:
        path = path.resolve()
        if not path.is_file():
            raise ValueError(f"Missing mesh {path}. Run python tools/prepare.py {path.stem}.")
        count, remainder = divmod(path.stat().st_size, 60)
        if remainder or not 1 <= count <= 20_000_000:
            raise ValueError("Invalid binary mesh size (expected 1..20000000 records of 60 bytes)")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        location = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        return cls(location.as_posix(), count, digest)


@dataclass(frozen=True)
class Scene:
    name: str
    sha256: str
    sphere_count: int
    triangle_count: int
    payload: str = field(repr=False)
    mesh: MeshSource | None = None


def _keys(table: dict, required: str, optional: str = "") -> None:
    if not isinstance(table, dict):
        raise ValueError("Expected a TOML table")
    missing = set(required.split()) - table.keys()
    extra = table.keys() - set(required.split()) - set(optional.split())
    if missing or extra:
        raise ValueError(f"Scene keys missing: {sorted(missing)}, unknown: {sorted(extra)}")


def _number(value: float, key: str) -> float:
    # Validate geometry in the same precision used by the workers.
    if type(value) not in (int, float):
        raise ValueError(f"{key} must be a number")
    try:
        result = FLOAT.unpack(FLOAT.pack(float(value)))[0]
    except OverflowError as error:
        raise ValueError(f"{key} exceeds float32 range") from error
    if not math.isfinite(result):
        raise ValueError(f"{key} must be finite")
    return result


def _vector(table: dict, key: str, default: Vector | None = None) -> Vector:
    value = table.get(key, default)
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{key} must contain three numbers")
    x, y, z = value
    return _number(x, key), _number(y, key), _number(z, key)


def _color(table: dict, key: str, default: Vector | None = None) -> Vector:
    color = _vector(table, key, default)
    source = table.get(key, color)
    if min(source) < 0 or (key == "albedo" and max(source) > 1):
        raise ValueError(f"Invalid {key} color")
    return color


def _difference(a: Vector, b: Vector) -> Vector:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _normal(a: Vector, b: Vector, message: str) -> Vector:
    x, y, z = a
    u, v, w = b
    normal = y * w - z * v, z * u - x * w, x * v - y * u
    if _number(sum(n * n for n in normal), "Squared normal length") == 0:
        raise ValueError(message)
    return normal


def _encode(*values: float) -> str:
    # Nine significant digits suffice for an IEEE 754 binary32 round trip.
    return " ".join(format(value, ".9g") for value in values)


def _camera(table: dict) -> str:
    _keys(table, "eye target fov", "up")
    eye = _vector(table, "eye")
    target = _vector(table, "target")
    up = _vector(table, "up", (0, 1, 0))
    fov = _number(table["fov"], "fov")
    if not 1 <= table["fov"] <= 179:
        raise ValueError("Vertical fov must be in [1, 179] degrees")
    _normal(_difference(target, eye), up, "Invalid camera direction or parallel up vector")
    return _encode(*eye, *target, *up, fov)


def _sky(data: dict) -> str:
    sky = data.get("environment", {})
    _keys(sky, "", "horizon zenith")
    horizon = _color(sky, "horizon", (1.0, 0.95, 0.85))
    zenith = _color(sky, "zenith", (0.49, 0.70, 0.98))
    return _encode(*horizon, *zenith)


def _environment(data: dict) -> str:
    ground = ZERO
    if "ground" in data:
        _keys(data["ground"], "albedo")
        ground = _color(data["ground"], "albedo")
    return _sky(data) + " " + _encode(int("ground" in data), *ground)


def _material(table: dict) -> str:
    return _encode(*_color(table, "albedo"), *_color(table, "emission", ZERO))


def _sphere(table: dict) -> str:
    _keys(table, "center radius albedo", "emission")
    center = _vector(table, "center")
    radius = _number(table["radius"], "radius")
    if radius <= 0 or _number(radius * radius, "Squared radius") == 0:
        raise ValueError("Sphere radius must be positive")
    return _encode(*center, radius) + " " + _material(table)


def _vertex_index(token: str, count: int) -> int:
    # The diffuse renderer uses positions only. Accept v, v/vt, v//vn, v/vt/vn.
    fields = token.split("/")
    if len(fields) > 3 or not fields[-1]:
        raise ValueError(f"Malformed OBJ face vertex {token!r}")
    for attribute in fields[1:]:
        if attribute and int(attribute) == 0:
            raise ValueError("OBJ indices cannot be zero")
    index = int(fields[0])
    if index == 0 or abs(index) > count:
        raise ValueError(f"OBJ vertex index {index} out of bounds")
    return index - 1 if index > 0 else count + index


def _face(tokens: list[str], vertices: list[Vector]) -> Iterator[Triangle]:
    if len(tokens) < 3:
        raise ValueError("An OBJ face needs at least three vertices")
    face = [vertices[_vertex_index(token, len(vertices))] for token in tokens]
    if len(face) > 3:
        # A fan is only valid for convex faces. Check the winding at every corner.
        first_normal = None
        for index, c in enumerate(face):
            a, b = face[index - 2], face[index - 1]
            normal = _normal(_difference(b, a), _difference(c, b), "Degenerate OBJ polygon")
            if first_normal is None:
                first_normal = normal
            elif sum(n * m for n, m in zip(normal, first_normal, strict=True)) <= 0:
                raise ValueError("Triangulate concave OBJ polygons before importing")
    for index in range(2, len(face)):
        yield face[0], face[index - 1], face[index]


def _mesh(directory: Path, table: dict) -> Iterator[Triangle]:
    name = table["file"]
    if not isinstance(name, str) or Path(name).is_absolute() or Path(name).suffix.lower() != ".obj":
        raise ValueError("Mesh file must be a relative OBJ path")
    path = directory / name
    scale = _number(table.get("scale", 1), "scale")
    if scale <= 0:
        raise ValueError("Mesh scale must be positive")
    translation = _vector(table, "translate", ZERO)
    vertices = []
    has_faces = False
    line_number = 0
    try:
        with path.open(encoding="utf-8-sig") as source:
            for line in source:
                line_number += 1
                tokens = line.partition("#")[0].split()
                if not tokens:
                    continue
                if tokens[0] == "v":
                    if len(tokens) < 4:
                        raise ValueError("An OBJ vertex needs three coordinates")
                    vertex = tuple(
                        _number(float(token) * scale + shift, "vertex")
                        for token, shift in zip(tokens[1:4], translation, strict=True)
                    )
                    vertices.append(vertex)
                elif tokens[0] == "f":
                    yield from _face(tokens[1:], vertices)
                    has_faces = True
    except (ValueError, OSError) as error:
        raise ValueError(f"{path}, line {line_number}: {error}") from error
    if not has_faces:
        raise ValueError(f"{path} contains no OBJ faces")


def _add_triangle(triangles: list[str], points: Triangle, material: str) -> None:
    if len(triangles) >= MAX_PRIMITIVES:
        raise ValueError(f"At most {MAX_PRIMITIVES} triangles per scene")
    a, b, c = points
    _normal(_difference(b, a), _difference(c, a), "Degenerate triangle")
    triangles.append(_encode(*a, *b, *c) + " " + material)


def _tables(data: dict, key: str) -> list[dict]:
    items = data.get(key, [])
    if not isinstance(items, list):
        raise ValueError(f"Expected an array of [[{key}]] tables")
    return items


def _lights(data: dict) -> str:
    lights = _tables(data, "lights")
    if len(lights) > 8:
        raise ValueError("At most eight point lights per cached mesh")
    fields = [str(len(lights))]
    for light in lights:
        _keys(light, "position intensity")
        fields.append(_encode(*_vector(light, "position"), *_color(light, "intensity")))
    return " ".join(fields)


def load_scene(path: Path) -> Scene:
    """Load assets once. Peers need neither a shared filesystem nor an OBJ reader."""
    path = _asset_path(Path(path))
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise ValueError(f"Cannot read scene {path}: {error}") from error
    if "cache" in data:
        _keys(data, "camera cache", "environment lights")
        name = data["cache"]
        if not isinstance(name, str) or Path(name).suffix != ".bin":
            raise ValueError("cache must identify a binary .bin geometry file")
        mesh = MeshSource.resolve(_asset_path(path.parent / name))
        camera = _camera(data["camera"])
        sky = _sky(data)
        payload = f"{camera} {sky} {_lights(data)}"
        key = hashlib.sha256(f"{payload} {mesh.sha256}".encode("ascii")).hexdigest()
        return Scene(path.name, key, 0, mesh.triangles, payload, mesh)

    _keys(data, "camera", "environment ground spheres triangles meshes")
    camera = _camera(data["camera"])
    environment = _environment(data)
    objects = _tables(data, "spheres")
    if len(objects) > MAX_PRIMITIVES:
        raise ValueError(f"At most {MAX_PRIMITIVES} spheres per scene")
    spheres = [_sphere(table) for table in objects]

    triangles = []
    for table in _tables(data, "triangles"):
        _keys(table, "a b c albedo", "emission")
        points = _vector(table, "a"), _vector(table, "b"), _vector(table, "c")
        _add_triangle(triangles, points, _material(table))
    for table in _tables(data, "meshes"):
        _keys(table, "file albedo", "emission scale translate")
        material = _material(table)
        for points in _mesh(path.parent, table):
            _add_triangle(triangles, points, material)

    counts = f"{len(spheres)} {len(triangles)}"
    payload = " ".join([camera, environment, counts, *spheres, *triangles])
    digest = hashlib.sha256(payload.encode("ascii")).hexdigest()
    return Scene(path.name, digest, len(spheres), len(triangles), payload)
