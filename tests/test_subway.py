"""Contract checks use a single triangle in a temporary directory, never benchmark geometry."""

import hashlib
import json
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from gfxhpc.scenes import load_scene
from tools import subway


def camera(x: float) -> dict:
    return {"eye": [x, 1, 2], "target": [0, 0, 0], "fov": 45}


class SubwayTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.mesh = self.root / "cache" / "subway.bin"
        self.mesh.parent.mkdir()
        record = struct.pack("<15f", -1, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 1, 0, 0, 0)
        self.mesh.write_bytes(record)
        self.info = self.mesh.with_suffix(".bin.json")
        self.metadata = {
            "preset": "subway",
            "triangles": 1,
            "sha256": hashlib.sha256(record).hexdigest(),
            "cameras": [
                {"name": "Train", **camera(1)},
                {"name": "unused", **camera(2)},
                {"name": "Platform", **camera(-1)},
            ],
            "point_lights": [{"position": [0, 2, 0], "intensity": [3, 3, 3]}],
        }

    def build(self, settings=None):
        calibration = None
        if settings is not None:
            calibration = self.root / "calibration.json"
            calibration.write_text(json.dumps(settings))
        subway.write_views(self.root, self.metadata, calibration)
        self.info.write_text(json.dumps(self.metadata))
        subway.verify(self.root)

    def test_select_by_name_using_one_mesh(self):
        self.build()
        platform = load_scene(subway.view_path(self.root, "Platform"))
        train = load_scene(subway.view_path(self.root, "Train"))
        self.assertEqual(platform.mesh, train.mesh)
        self.assertNotEqual(platform.sha256, train.sha256)
        self.assertTrue(platform.payload.startswith("-1 1 2 "))
        self.assertTrue(train.payload.startswith("1 1 2 "))

    def test_manual_views_without_embedded_cameras(self):
        self.metadata["cameras"] = []
        self.build(
            {
                "Platform": camera(-4),
                "Train": camera(4),
                "environment": {"zenith": [0, 0, 0]},
                "lights": [{"position": [0, 1, 2], "intensity": [4, 5, 6]}],
            }
        )
        for name in subway.CAMERAS:
            self.assertTrue(load_scene(subway.view_path(self.root, name)).payload.endswith("4 5 6"))

    def test_missing_or_ambiguous_named_camera(self):
        with self.assertRaisesRegex(ValueError, "Train"):
            self.build({"Platform": camera(2)})
        self.metadata["cameras"].pop()
        with self.assertRaisesRegex(ValueError, "Platform"):
            self.build()
        self.metadata["cameras"].extend([{"name": "Platform", **camera(-1)}] * 2)
        with self.assertRaisesRegex(ValueError, "Platform"):
            self.build()

    def test_invalid_calibration(self):
        invalid = [
            {"Platform": camera(1), "Train": camera(1 + 1e-10)},
            {"Platform": camera(-2), "Train": {**camera(1), "target": [1, 1, 2]}},
            {"Platform": {**camera(-1), "fov": 180}, "Train": camera(2)},
            {"lights": self.metadata["point_lights"] * 9},
            {"lights": [{"position": [0, 1, 2], "intensity": [1, -1, 0]}]},
            {"environment": {"zenith": [0, float("inf"), 1]}},
        ]
        for settings in invalid:
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.build(settings)

    def test_detect_mixed_lighting_even_after_rehashing_one_view(self):
        self.build()
        path = subway.view_path(self.root, "Train")
        path.write_bytes(path.read_bytes().replace(b"[3, 3, 3]", b"[1, 1, 1]"))
        with self.assertRaisesRegex(ValueError, "Changed Subway view"):
            subway.verify(self.root)
        self.metadata["view_sha256"]["Train"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.info.write_text(json.dumps(self.metadata))
        with self.assertRaisesRegex(ValueError, "same environment"):
            subway.verify(self.root)

    def test_detect_corrupt_mesh(self):
        self.build()
        self.mesh.write_bytes(bytes(60))
        with self.assertRaisesRegex(ValueError, "mesh differs"):
            subway.verify(self.root)
