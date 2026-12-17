"""Convert the active Blender view layer into the static triangle format used by GFX Research HPC."""

from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, unquote

import bpy
import numpy as np
from mathutils import Vector

MAX_TRIANGLES = 20_000_000
CHUNK_SIZE = 65_536
NEUTRAL = (0.65, 0.65, 0.65, 0.0, 0.0, 0.0)
TO_Y_UP = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], dtype=np.float64)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--capture-lights", action="store_true")
    parser.add_argument("--material", choices=("diffuse", "neutral"), default="diffuse")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    if not math.isfinite(args.scale) or args.scale <= 0:
        parser.error("--scale must be positive and finite")
    if not args.source.is_file():
        parser.error(f"Missing input: {args.source}")
    args.source = args.source.resolve()
    args.output = args.output.resolve()
    if args.source in (args.output, Path(str(args.output) + ".json")):
        parser.error("Choose a separate output file")
    return args


def import_gltf(path: Path, output: Path) -> set[str]:
    if path.suffix.lower() == ".glb":
        return bpy.ops.import_scene.gltf(filepath=str(path), import_pack_images=False)

    # External 4K textures can outweigh the geometry. Only load geometry buffers
    # and constant material factors. Work in a private copy for read-only datasets.
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    for key in ("textures", "images", "samplers"):
        data.pop(key, None)
    for material in data.get("materials", []):
        for key in ("normalTexture", "occlusionTexture", "emissiveTexture"):
            material.pop(key, None)
        pbr = material.get("pbrMetallicRoughness", {})
        pbr.pop("baseColorTexture", None)
        pbr.pop("metallicRoughnessTexture", None)
        extensions = material.get("extensions", {})
        for key in list(extensions):
            if key != "KHR_materials_emissive_strength":
                del extensions[key]
    outputs = {output, Path(str(output) + ".json").resolve()}
    for buffer in data.get("buffers", []):
        uri = buffer.get("uri", "")
        if uri.startswith("data:"):
            continue
        if not uri or "://" in uri:
            raise ValueError("Provide local glTF buffers")
        buffer_path = path.parent / unquote(uri.replace("\\", "/"))
        if not buffer_path.is_file():
            raise ValueError(f"Missing glTF buffer: {buffer_path}")
        if buffer_path.resolve() in outputs:
            raise ValueError("Choose an output path distinct from the original glTF buffers")
        buffer["uri"] = quote(buffer_path.as_posix(), safe="/:")

    with tempfile.TemporaryDirectory() as directory:
        temporary = Path(directory) / "geometry.gltf"
        temporary.write_text(json.dumps(data), encoding="utf-8")
        return bpy.ops.import_scene.gltf(filepath=str(temporary), import_pack_images=False)


def import_file(path: Path, output: Path) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    suffix = path.suffix.lower()
    if suffix in (".gltf", ".glb"):
        status = import_gltf(path, output)
    elif suffix == ".fbx":
        status = bpy.ops.import_scene.fbx(
            filepath=str(path), use_image_search=False, use_anim=False, use_custom_normals=False
        )
    elif suffix == ".blend":
        status = bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    elif suffix == ".obj":
        status = bpy.ops.wm.obj_import(filepath=str(path))
    else:
        raise ValueError("Expected .gltf, .glb, .fbx, .obj or .blend")
    if "FINISHED" not in status:
        raise RuntimeError(f"Blender failed to import {path.name}")
    bpy.context.view_layer.update()


def material_factors(material) -> tuple[float, ...]:
    if material is None:
        return NEUTRAL

    albedo = material.diffuse_color[:3]
    emission = (0.0, 0.0, 0.0)
    if material.use_nodes:
        nodes = material.node_tree.nodes
        output = next(
            (n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None
        )
        links = output.inputs["Surface"].links if output else ()
        shader = links[0].from_node if links else None
        if shader and shader.type == "BSDF_PRINCIPLED":
            albedo = shader.inputs["Base Color"].default_value[:3]
            color = shader.inputs["Emission Color"].default_value[:3]
            strength = shader.inputs["Emission Strength"].default_value
            emission = tuple(component * strength for component in color)
        elif shader and shader.type == "EMISSION":
            albedo = (0.0, 0.0, 0.0)
            color = shader.inputs["Color"].default_value[:3]
            strength = shader.inputs["Strength"].default_value
            emission = tuple(component * strength for component in color)
    return (*albedo, *emission)


def material_table(obj) -> np.ndarray:
    rows = [material_factors(slot.material) for slot in obj.material_slots]
    factors = np.array(rows or [NEUTRAL], dtype=np.float32)
    if not np.isfinite(factors).all():
        raise ValueError(f"Invalid material on {obj.name}")
    np.clip(factors[:, :3], 0, 1, out=factors[:, :3])
    np.maximum(factors[:, 3:], 0, out=factors[:, 3:])
    return factors


def camera_parameters(camera, matrix, scale: float) -> dict:
    frame = camera.view_frame(scene=bpy.context.scene)
    spans = [v.y / abs(v.z) for v in frame]
    fov = math.degrees(2 * math.atan((max(spans) - min(spans)) / 2))
    rotation = matrix.to_quaternion()
    eye = scale * (TO_Y_UP @ matrix.translation)
    forward = TO_Y_UP @ (rotation @ Vector((0, 0, -1)))
    up = TO_Y_UP @ (rotation @ Vector((0, 1, 0)))
    return {
        "eye": eye.tolist(),
        "target": (eye + forward).tolist(),
        "up": up.tolist(),
        "fov": fov,
    }


def point_parameters(light, matrix, scale: float) -> dict:
    """Approximate each Blender point lamp by an isotropic point source."""
    position = scale * (TO_Y_UP @ matrix.translation)
    # Compensate for scaling the geometry under inverse-square attenuation.
    power = light.energy * scale**2 / (4 * math.pi)
    return {
        "position": position.tolist(),
        "intensity": [power * component for component in light.color],
    }


def mesh_chunks(obj, matrix, scale: float, material: str):
    mesh = obj.data
    mesh.calc_loop_triangles()
    faces = mesh.loop_triangles
    if not faces:
        return

    # Read entire Blender arrays once per instance. Expand indexed positions in
    # bounded chunks to avoid allocating the whole unindexed scene in memory.
    vertices = np.empty((len(mesh.vertices), 3), dtype=np.float32)
    indices = np.empty((len(faces), 3), dtype=np.int32)
    mesh.vertices.foreach_get("co", vertices.ravel())
    faces.foreach_get("vertices", indices.ravel())
    transform = scale * (TO_Y_UP @ np.asarray(matrix)[:3, :])
    if material == "diffuse":
        palette = material_table(obj)
        slots = np.empty(len(faces), dtype=np.int32)
        faces.foreach_get("material_index", slots)
        if slots.min() < 0 or slots.max() >= len(palette):
            raise ValueError(f"Invalid material index on {obj.name}")

    for start in range(0, len(faces), CHUNK_SIZE):
        chunk = slice(start, start + CHUNK_SIZE)
        positions = vertices[indices[chunk]]
        records = np.empty((len(positions), 15), dtype="<f4")
        points = records[:, :9].reshape(-1, 3, 3)
        points[:] = positions @ transform[:, :3].T + transform[:, 3]
        if not np.isfinite(points).all():
            raise ValueError(f"Out-of-range vertex on {obj.name}")
        if material == "neutral":
            records[:, 9:] = NEUTRAL
        else:
            records[:, 9:] = palette[slots[chunk]]

        a, b, c = points.swapaxes(0, 1)
        normal = np.cross(b - a, c - a)
        area_squared = np.sum(normal * normal, axis=1)
        if not np.isfinite(area_squared).all():
            raise ValueError(f"Out-of-range triangle on {obj.name}")
        valid = area_squared > 0
        skipped = len(valid) - int(valid.sum())
        yield records[valid] if skipped else records, skipped


def export_scene(stream, args: argparse.Namespace) -> dict:
    bounds = np.array([[np.inf] * 3, [-np.inf] * 3])
    count = skipped = instances = 0
    cameras = []
    lights = []
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for instance in depsgraph.object_instances:
        obj = instance.object
        if obj.hide_render or not instance.show_self:
            continue
        matrix = instance.matrix_world
        if obj.type == "CAMERA" and obj.data.type == "PERSP":
            view = camera_parameters(obj.data, matrix, args.scale)
            cameras.append({"name": obj.name, **view})
        if args.capture_lights and obj.type == "LIGHT" and obj.data.type == "POINT":
            lights.append(point_parameters(obj.data, matrix, args.scale))
        if obj.type != "MESH":
            continue
        instances += 1
        for records, rejected in mesh_chunks(obj, matrix, args.scale, args.material):
            skipped += rejected
            if len(records) == 0:
                continue
            count += len(records)
            if count > MAX_TRIANGLES:
                raise ValueError(f"Scene exceeds {MAX_TRIANGLES} triangles")
            points = records[:, :9].reshape(-1, 3)
            bounds[0] = np.minimum(bounds[0], points.min(axis=0))
            bounds[1] = np.maximum(bounds[1], points.max(axis=0))
            stream.write(memoryview(records).cast("B"))

    if not count:
        raise ValueError("No nondegenerate triangles in the active view layer")
    return {
        "triangles": count,
        "bounds": bounds.tolist(),
        "cameras": cameras,
        "point_lights": sorted(lights, key=lambda x: (x["position"], x["intensity"])),
        "material": args.material,
        "skipped": skipped,
        "source": args.source.name,
        "blender": bpy.app.version_string,
        "scale": args.scale,
        "mesh_instances": instances,
        "frame": bpy.context.scene.frame_current,
    }


def canonical_order(path: Path) -> None:
    """Remove nondeterministic face ordering from the imported geometry.

    Compare the bytes of whole little-endian records, preserving each
    triangle's winding and material. Memory mapping bounds temporary storage.
    """
    records = np.memmap(path, dtype="V60", mode="r+")
    try:
        records.sort()
        records.flush()
    finally:
        del records


def main() -> None:
    args = arguments()
    import_file(args.source, args.output)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as directory:
        binary = Path(directory) / "triangles.bin"
        metadata = Path(directory) / "metadata.json"
        with binary.open("wb") as stream:
            info = export_scene(stream, args)
        canonical_order(binary)
        info["ordering"] = "lexicographic-le-record"
        metadata.write_text(json.dumps(info, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        binary.replace(args.output)
        metadata.replace(str(args.output) + ".json")
    print(f"Exported {info['triangles']} triangles, skipped {info['skipped']}")


if __name__ == "__main__":
    main()
