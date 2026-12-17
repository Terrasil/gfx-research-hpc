import hashlib
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from gfxhpc.scenes import load_scene

CAMERA = """
[camera]
eye = [0, 1, 5]
target = [0, 1, 0]
fov = 40
"""
SPHERE = """
[[spheres]]
center = [0, 1, 0]
radius = 1
albedo = [0.5, 0.25, 0]
emission = [3, 5, 7]
"""
TRIANGLE = """
[[triangles]]
a = [0, 0, 0]
b = [1, 0, 0]
c = [0, 1, 0]
albedo = [1, 1, 1]
"""
MESH = """
[[meshes]]
file = "quad.obj"
scale = 2
translate = [-1, 0, 1]
albedo = [0, 1, 0]
"""
QUAD = """
v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
"""


class SceneTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.scene = Path(directory.name) / "scene.toml"
        self.mesh = self.scene.with_name("quad.obj")

    def load(self, source: str):
        self.scene.write_text(source, encoding="utf-8")
        return load_scene(self.scene)

    def test_native_payload_order(self):
        scene = self.load(
            CAMERA
            + """
[environment]
horizon = [3, 2, 1]
zenith = [0, 0, 0]
[ground]
albedo = [0, 0.5, 1]
"""
            + TRIANGLE
            + SPHERE
        )
        self.assertEqual(scene.name, "scene.toml")
        self.assertEqual(scene.sphere_count, 1)
        self.assertEqual(scene.triangle_count, 1)
        self.assertEqual(
            scene.payload,
            "0 1 5 0 1 0 0 1 0 40 3 2 1 0 0 0 1 0 0.5 1 1 1 "
            "0 1 0 1 0.5 0.25 0 3 5 7 "
            "0 0 0 1 0 0 0 1 0 1 1 1 0 0 0",
        )
        self.assertEqual(scene.sha256, hashlib.sha256(scene.payload.encode("ascii")).hexdigest())
        with self.assertRaises(FrozenInstanceError):
            scene.payload = ""

    def test_sky_only_and_defaults(self):
        scene = self.load(CAMERA)
        self.assertEqual(scene.payload.split()[16:], ["0"] * 6)
        explicit = self.load(CAMERA + "[environment]\nhorizon = [1, 0.95, 0.85]\n")
        self.assertEqual(scene.sha256, explicit.sha256)

    def test_obj_relative_indices_transform_and_fan(self):
        self.mesh.write_text(QUAD + "f -4 -3/2 -2//1 -1/2/3 # quad\n")
        scene = self.load(CAMERA + MESH)
        self.assertEqual(scene.triangle_count, 2)
        self.assertEqual(
            scene.payload.split()[22:],
            ("-1 0 1 1 0 1 1 2 1 0 1 0 0 0 0 -1 0 1 1 2 1 -1 2 1 0 1 0 0 0 0").split(),
        )
        self.mesh.write_text(QUAD + "f 1 2 3\nf 1 3 4\n")
        self.assertEqual(load_scene(self.scene).sha256, scene.sha256)
        self.mesh.write_text(QUAD + "f 1 2 3\n")
        self.assertNotEqual(load_scene(self.scene).sha256, scene.sha256)

    def test_invalid_scene(self):
        for source in (
            "",
            CAMERA + "[unexpected]\n",
            CAMERA + "up = [0, 0, 1]\n",
            CAMERA.replace("40", "180"),
            CAMERA.replace("0, 1, 0", "0, 1, 5"),
            CAMERA + "[ground]\n",
            CAMERA + "[environment]\nzenith = [0, -0.5, 1]\n",
            CAMERA + SPHERE.replace("0.5", "1.1"),
            CAMERA + SPHERE.replace("3, 5, 7", "3, nan, 7"),
            CAMERA + SPHERE.replace("radius = 1", "radius = 0"),
            CAMERA + SPHERE.replace("radius = 1", "radius = 1e99"),
            CAMERA + SPHERE.replace("0, 1, 0", "true, 0"),
            CAMERA + SPHERE.replace("0, 1, 0", "true, 1, 0"),
            CAMERA + TRIANGLE.replace("0, 1, 0", "2, 0, 0"),
            CAMERA + MESH,
            CAMERA + MESH.replace("quad.obj", "quad.ply"),
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                self.load(source)

    def test_invalid_obj(self):
        for extra in (
            "",
            "f 0 1 2",
            "f 1 2",
            "f 1 2 4/0",
            "f 1 1 3",
            "f -5 1 2",
            "v 0 nan 1\nf 1 2 5",
            "v 0.5 0.25 0\nf 1 2 3 5 4",
        ):
            self.mesh.write_text(QUAD + extra)
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.load(CAMERA + MESH)

    @patch("gfxhpc.scenes.MAX_PRIMITIVES", 1)
    def test_primitive_limit_includes_expanded_meshes(self):
        self.mesh.write_text(QUAD + "f 1 2 3\n")
        with self.assertRaisesRegex(ValueError, "triangles"):
            self.load(CAMERA + TRIANGLE + MESH)
        with self.assertRaisesRegex(ValueError, "spheres"):
            self.load(CAMERA + SPHERE * 2)
