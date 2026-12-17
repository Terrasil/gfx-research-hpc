"""Offline checks for the official scene downloader."""

import hashlib
import io
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from tools import fetch


class Response(io.BytesIO):
    status = 206

    def __init__(self, data, interval):
        first, last = map(int, interval.removeprefix("bytes=").split("-"))
        self.headers = {"Content-Range": f"bytes {first}-{last}/{len(data)}"}
        super().__init__(data[first : last + 1])

    @staticmethod
    def geturl():
        return "https://example.test/asset.zip"


class FetchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(redirect_stderr(io.StringIO()))
        self.data = b"static scene" * 100
        self.file = fetch.File(
            "dir/model.bin", len(self.data), hashlib.sha256(self.data).hexdigest()
        )

    def test_selective_download_and_reuse(self):
        stream = io.BytesIO()
        with ZipFile(stream, "w") as archive:
            archive.writestr(self.file.member, self.data, compress_type=ZIP_DEFLATED)
            archive.writestr("dir/unwanted.bin", bytes(1024 * 1024))
        payload = stream.getvalue()
        source = fetch.Source(Response.geturl(), len(payload), (self.file,))
        self.enterContext(patch.dict(fetch.SOURCES, {"demo": source}))

        def request(url, interval):
            return Response(payload, interval)

        with patch.object(fetch, "request", side_effect=request) as get:
            result = fetch.fetch("demo", self.root)
            self.assertEqual(result.read_bytes(), self.data)
            self.assertEqual(list(result.parent.iterdir()), [result])
            self.assertEqual(get.call_count, 2)
            get.reset_mock()
            self.assertEqual(fetch.fetch("demo", self.root), result)
            get.assert_not_called()
            result.write_bytes(bytes(len(self.data)))
            with self.assertRaisesRegex(ValueError, "differs"):
                fetch.fetch("demo", self.root)
            self.assertEqual(result.read_bytes(), bytes(len(self.data)))

    def test_bad_content_range_rejected(self):
        response = Response(b"1234", "bytes=0-2")
        with patch.object(fetch, "request", return_value=response):
            with self.assertRaisesRegex(ValueError, "ZIP range"):
                fetch.ArchiveReader(Response.geturl(), 4)

    def test_incomplete_or_corrupt_file_leaves_no_output(self):
        for data in (self.data[:-1], self.data + b"!", bytes(len(self.data))):
            with self.assertRaises(ValueError):
                fetch.store(io.BytesIO(data), self.file, self.root)
            self.assertEqual(list(self.root.iterdir()), [])
