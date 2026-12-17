"""Exercise the public single-image API and custom scene provenance on a real CPU."""

import hashlib
import io
import json
import struct
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from gfxhpc import Device, Image, Plan, load_config, load_scene, render, run
from gfxhpc.build import ROOT

SCENE = """
[camera]
eye = [0, 0, 4]
target = [0, 0, 0]
fov = 60

[[meshes]]
file = "panel.obj"
albedo = [0, 0, 0]
emission = [2, 0, 0]

[[spheres]]
center = [0, 0, 1]
radius = 0.5
albedo = [0, 0, 0]
emission = [0, 1, 0]
"""

PANEL = """
v -10 -10 0
v 10 -10 0
v 10 10 0
v -10 10 0
f 1 2 3 4
"""


class RenderingTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.scene = self.root / "sample scene.toml"
        self.scene.write_text(SCENE, encoding="utf-8")
        self.mesh = self.root / "panel.obj"
        self.mesh.write_text(PANEL, encoding="utf-8")

    def test_path_tracing_keeps_linear_hdr_and_nearest_object(self):
        image = render(self.scene, width=17, height=9, samples=4)
        self.assertIsInstance(image, Image)
        self.assertEqual(image.row_counts, {"r0/cpu:0": 9})
        pixels = list(struct.iter_unpack("<3f", image.pixels))
        self.assertEqual(len(pixels), 17 * 9)
        self.assertEqual(pixels[0], (2, 0, 0))
        self.assertEqual(pixels[4 * 17 + 8], (0, 1, 0))

        linear = self.root / "output/frame.rgb32f"
        image.save(linear)
        self.assertEqual(linear.read_bytes(), image.pixels)
        self.assertEqual(hashlib.sha256(image.pixels).hexdigest(), image.sha256)
        png = linear.with_suffix(".png")
        image.save(png)
        self.assertEqual(png.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        with self.assertRaises(ValueError):
            image.save(linear.with_suffix(".jpg"))

    def test_ao_is_grayscale_and_independent_of_thread_count(self):
        settings = dict(width=17, height=9, algorithm="ao", samples=32)
        one = Plan("single", (Device("cpu", 0, 1, 1),))
        scene = load_scene(self.scene)
        expected = render(self.scene, plan=one, **settings)
        self.mesh.unlink()
        actual = render(scene, **settings)
        self.assertEqual(actual.pixels, expected.pixels)
        shades = set()
        for r, g, b in struct.iter_unpack("<3f", actual.pixels):
            self.assertEqual(r, g)
            self.assertEqual(g, b)
            shades.add(r)
        self.assertGreater(len(shades), 1)
        self.assertTrue(all(0 <= shade <= 1 for shade in shades))

    def test_invalid_frame_and_plan(self):
        cpu = Device("cpu", 0, 2, 1)
        for options in (
            {"width": 0},
            {"samples": True},
            {"algorithm": "ao", "depth": 2},
            {"plan": Plan("duplicates", (cpu, cpu))},
            {"plan": Plan("missing rank", (replace(cpu, rank=1),))},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                render(self.scene, **options)

    def test_transfer_checks_contents_even_when_a_scene_is_renamed(self):
        profile = self.root / "experiment.toml"
        template = (ROOT / "configs/demo.toml").read_text(encoding="utf-8")
        profile.write_text(template.replace('"corridor"', '"sample scene.toml"'), encoding="utf-8")
        config = load_config(profile)
        work = replace(config.workload, width=17, height=9, samples=(1,), reference_samples=4)
        config = replace(
            config,
            workload=work,
            measurement=replace(config.measurement, repeats=1, warmup=0),
            search=replace(config.search, pilot_rows=3, keep=1),
        )
        grid = self.root / "grid"
        with redirect_stdout(io.StringIO()):
            summary = run(config, grid)
        manifest = json.loads((grid / "manifest.json").read_text(encoding="utf-8"))
        scene_info = manifest["settings"]["workload"]["scene"]
        self.assertNotIn("payload", scene_info)
        self.assertEqual(scene_info["sha256"], load_scene(self.scene).sha256)
        self.assertEqual(scene_info["sha256"], summary["scene_key"])

        renamed = self.scene.rename(self.root / "renamed.toml")
        transfer = replace(
            config,
            workload=replace(work, scene=load_scene(renamed)),
            search=replace(config.search, strategy="transfer"),
        )
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "different scene"):
            run(transfer, self.root / "transfer", grid)
