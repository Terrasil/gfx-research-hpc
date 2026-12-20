import struct
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from gfxhpc import load_scene, render
from gfxhpc.config import Candidate, Device, Frame, Plan
from gfxhpc.workers import Pool

VIEW = """cache = "panel.bin"
[camera]
eye = [0, 0, 1]
target = [0, 0, 0]
fov = 40
[environment]
horizon = [0,0,0]
zenith = [0,0,0]
"""
LIGHT = """
[[lights]]
position = [0, 0, 1]
intensity = [2, 0, 0]
"""
PANEL = struct.pack("<15f", -4, -4, 0, 4, -4, 0, 0, 4, 0, 0.6, 0.6, 0.6, 0, 0, 0)


class MeshTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.mesh = Path(directory.name) / "panel.bin"
        self.view = self.mesh.with_suffix(".toml")
        self.mesh.write_bytes(PANEL)
        self.view.write_text(VIEW + LIGHT, encoding="utf-8")

    def test_relocated_scene_and_cache(self):
        from gfxhpc.scenes import ROOT

        with patch("gfxhpc.scenes.ASSETS", self.view.parent):
            scene = load_scene(ROOT / "assets" / self.view.name)
            self.assertEqual(scene.mesh.local_path(), self.mesh.resolve())
            self.view.write_text(VIEW.replace("panel.bin", (ROOT / "assets" / "panel.bin").as_posix()), encoding="utf-8")
            self.assertEqual(load_scene(self.view).mesh, scene.mesh)

    def test_geometry_reused_when_light_changes(self):
        lit = load_scene(self.view)
        self.view.write_text(VIEW, encoding="utf-8")
        dark = load_scene(self.view)
        self.assertNotEqual(lit.sha256, dark.sha256)
        self.assertEqual(lit.mesh, dark.mesh)

        plan = Plan("CPU", (Device("cpu", 0, 1, 1),))
        job = Candidate("image", 4, 1, plan)
        with Pool() as pool:
            pool.open((plan,))
            worker = next(iter(pool.workers.values()))
            with patch.object(worker, "send", wraps=worker.send) as transmit:
                frames = []
                for scene in (lit, dark, lit):
                    pool.prepare(Frame("path", scene, 4, 2), job, [0, 1], 123)
                    pool.render(1)
                    frames.append(pool.image())
            uploads = [call for call in transmit.call_args_list if call.args[0].startswith("mesh ")]
            self.assertEqual(len(uploads), 1)
        self.assertEqual(frames[0], frames[2])
        self.assertEqual(frames[1], bytes(96))
        for r, g, b in struct.iter_unpack("<3f", frames[0]):
            self.assertGreater(r, 0)
            self.assertEqual((g, b), (0, 0))

    def test_corrupt_or_different_mesh(self):
        scene = load_scene(self.view)
        invalid = replace(scene, mesh=replace(scene.mesh, sha256="0" * 64))
        with self.assertRaisesRegex(RuntimeError, "hash differs"):
            render(invalid, width=8, height=8)
        self.mesh.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "size"):
            load_scene(self.view)
        self.mesh.unlink()
        with self.assertRaisesRegex(ValueError, "prepare.py"):
            load_scene(self.view)

    def test_reject_invalid_lights(self):
        for lights in (LIGHT * 9, LIGHT.replace("2, 0", "-2, 0")):
            self.view.write_text(VIEW + lights, encoding="utf-8")
            with self.assertRaises(ValueError):
                load_scene(self.view)
