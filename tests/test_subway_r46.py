"""Small ZIP fixtures exercise the pinned R46 importer without model redistribution."""

import hashlib
import unittest
import warnings
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from tools import subway


class R46Tests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.staging = self.root / "staging"
        self.staging.mkdir()
        self.archive = self.root / "subway.zip"
        self.data = b"tiny input"
        self.digest = hashlib.sha256(self.data).hexdigest()
        self.enterContext(patch.object(subway, "R46_SIZE", len(self.data)))
        self.enterContext(patch.object(subway, "R46_SHA256", self.digest))

    def test_extract_only_known_member(self):
        with ZipFile(self.archive, "w", ZIP_DEFLATED) as package:
            package.writestr(subway.R46_MODEL, self.data)
            package.writestr("../outside", b"unrelated")
            package.writestr("textures/image.jpeg", b"unrelated")
        result = subway.extract_r46(self.archive, self.staging)
        self.assertEqual(list(self.staging.iterdir()), [self.staging / "Metro.fbx"])
        self.assertEqual(result.read_bytes(), self.data)
        self.assertFalse((self.root / "outside").exists())

    def test_invalid_archive_or_unexpected_model(self):
        self.archive.write_bytes(b"not a zip")
        with self.assertRaisesRegex(ValueError, "R46 ZIP"):
            subway.extract_r46(self.archive, self.staging)
        for name, payload in (
            ("other.fbx", self.data),
            (subway.R46_MODEL, self.data + b"oversized"),
            (subway.R46_MODEL, self.data[::-1]),
        ):
            with self.subTest(name=name, payload=payload):
                with ZipFile(self.archive, "w") as package:
                    package.writestr(name, payload)
                with self.assertRaisesRegex(ValueError, "R46"):
                    subway.extract_r46(self.archive, self.staging)

    def test_duplicate_member_is_ambiguous(self):
        with warnings.catch_warnings(), ZipFile(self.archive, "w") as package:
            warnings.filterwarnings("ignore", message="Duplicate name")
            package.writestr(subway.R46_MODEL, self.data)
            package.writestr(subway.R46_MODEL, self.data)
        with self.assertRaisesRegex(ValueError, "Expected one"):
            subway.extract_r46(self.archive, self.staging)

    def test_preset_requires_original_hash_and_scale(self):
        metadata = {"source_sha256": self.digest, "scale": 1.0}
        self.assertEqual(
            subway.calibration_file(self.root, metadata, None),
            self.root / "scenes" / "benchmarks" / "subway-r46.json",
        )
        metadata["scale"] = 0.01
        with self.assertRaisesRegex(ValueError, "scale"):
            subway.calibration_file(self.root, metadata, None)
        manual = self.root / "manual.json"
        self.assertEqual(subway.calibration_file(self.root, metadata, manual), manual)
        metadata["source_sha256"] = "0" * 64
        self.assertIsNone(subway.calibration_file(self.root, metadata, None))
