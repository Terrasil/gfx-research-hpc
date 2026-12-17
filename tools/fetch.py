"""Fetch pinned geometry and license notices for the GFX Research HPC scenes.

Only the listed members are written. No texture, engine script or executable is
installed. Check the original terms for your planned use of each scene.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import sys
import tempfile
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from typing import BinaryIO
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

BLOCK = 1024 * 1024
KHRONOS = "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/main"


@dataclass(frozen=True)
class File:
    member: str
    size: int
    sha256: str

    @property
    def name(self) -> str:
        return self.member.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Source:
    url: str
    size: int | None
    files: tuple[File, ...]


BISTRO_NOTICES = (
    File(
        "Bistro_v5_2/LICENSE.txt",
        19044,
        "9a9ef3c33320eebe6126b0c7dc327885806bde242283bbe6e4ae77641ad703e4",
    ),
    File(
        "Bistro_v5_2/README.txt",
        1686,
        "c87c5b60992cedee49fce1ea9bfe10cf60498ebf1113685b723d6dc9006c2bef",
    ),
)

SOURCES = {
    "sponza": Source(
        KHRONOS,
        None,
        (
            File(
                "Models/Sponza/glTF/Sponza.gltf",
                167176,
                "646c10cbc8fab990ca29f363e90e2d65155f3a3569506852eb1434a9465b9501",
            ),
            File(
                "Models/Sponza/glTF/Sponza.bin",
                9528220,
                "fdbdbfb6a76edeb6626f28a1401bc1536bb1c864131a64e90fbc3df2d2d191bd",
            ),
            File(
                "LICENSES/LicenseRef-CRYENGINE-Agreement.txt",
                110,
                "c2de7a35707b79c55313b6c619cf408cc7d8ed174c6fa9f357cb2c2e91153cb5",
            ),
        ),
    ),
    "sponza-intel": Source(
        "https://cdrdv2.intel.com/v1/dl/getContent/830833",
        3987608266,
        (
            File(
                "main_sponza/NewSponza_Main_glTF_003.gltf",
                691352,
                "e04c4c540c74bdddcbd3f590a85c14119bfd5839702246a23b3a737c0cce2400",
            ),
            File(
                "main_sponza/NewSponza_Main_glTF_003.bin",
                139973456,
                "903d443b46b51c8397c25b65286d9f9e111121f12a3e0e303f19019982568d6b",
            ),
            File(
                "main_sponza/credits_license.txt",
                15921,
                "3f981e31f8de04f3754e63d7c259a0a78f71db8f01b5155c58cac52fb79cc2b9",
            ),
        ),
    ),
    "emerald-square": Source(
        "https://developer.nvidia.com/emerald-square",
        617345248,
        (
            File(
                "EmeraldSquare_v4_1/EmeraldSquare_Day.fbx",
                147767216,
                "19e44211a976276b10fa68e5c89930f999ae6a729f0a378cee130a594fb3fda8",
            ),
            File(
                "EmeraldSquare_v4_1/LICENSE.txt",
                344,
                "9a337ff1b59fa61e0a2c295d95d32c647de4f39d000e8f0d31702865b99bccf1",
            ),
            File(
                "EmeraldSquare_v4_1/README.txt",
                1398,
                "e6f63185714ee8df3ec74763db910495b5dbc28878e8d35cb570454c6851e9ad",
            ),
        ),
    ),
    "bistro-exterior": Source(
        "https://developer.nvidia.com/bistro",
        894377473,
        (
            File(
                "Bistro_v5_2/BistroExterior.fbx",
                119845216,
                "471991629c7e35a88338c48f3565390ad19cc5d1d7c7e067fc2a60b4f3b5f195",
            ),
            *BISTRO_NOTICES,
        ),
    ),
    "bistro-interior": Source(
        "https://developer.nvidia.com/bistro",
        894377473,
        (
            File(
                "Bistro_v5_2/BistroInterior.fbx",
                41822352,
                "f18aea42854112e59752f14596e557c3d011e3526caf6a1bd55ce0e51881c11e",
            ),
            *BISTRO_NOTICES,
        ),
    ),
}


def request(url: str, interval: str | None = None):
    headers = {"Accept-Encoding": "identity", "User-Agent": "GFX Research HPC scene fetcher"}
    if interval:
        headers["Range"] = interval
    return urlopen(Request(url, headers=headers), timeout=90)


class ArchiveReader(io.RawIOBase):
    """Expose a ZIP to zipfile without storing several GB of unrelated files."""

    def __init__(self, url: str, size: int):
        self.url = url
        self.size = size
        self.position = 0
        self.start = 0
        self.buffer = b""
        self.window = 256 * 1024
        self._load(max(0, size - self.window))

    def _load(self, start: int) -> None:
        end = min(start + self.window, self.size) - 1
        expected = f"bytes {start}-{end}/{self.size}"
        with request(self.url, f"bytes={start}-{end}") as response:
            if response.status != 206 or response.headers.get("Content-Range") != expected:
                raise ValueError(
                    "The server did not return the expected ZIP range. "
                    "Check the archive version or download the original manually."
                )
            # Reuse the official redirect for the rest of this archive.
            self.url = response.geturl()
            self.buffer = response.read(end - start + 2)
        if len(self.buffer) != end - start + 1:
            raise ValueError("Incomplete HTTP range")
        self.start = start

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.position

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        bases = {os.SEEK_SET: 0, os.SEEK_CUR: self.position, os.SEEK_END: self.size}
        position = bases[whence] + offset
        if not 0 <= position <= self.size:
            raise ValueError("Unexpected ZIP offset")
        self.position = position
        return position

    def read(self, size: int = -1) -> bytes:
        remaining = self.size - self.position
        count = remaining if size < 0 else min(remaining, size)
        if count > 16 * BLOCK:
            raise ValueError("Unexpected ZIP metadata size")
        result = bytearray()
        while len(result) < count:
            if not self.start <= self.position < self.start + len(self.buffer):
                self._load(self.position)
            offset = self.position - self.start
            part = self.buffer[offset : offset + count - len(result)]
            result.extend(part)
            self.position += len(part)
        return bytes(result)


def verified(path: Path, file: File) -> bool:
    if not path.exists():
        return False
    if path.is_file() and path.stat().st_size == file.size:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == file.sha256:
                return True
    raise ValueError(f"{path} differs from the pinned file. Move it aside before retrying.")


def store(stream: BinaryIO, file: File, directory: Path) -> None:
    print(f"Downloading {file.name} ({file.size:,} bytes)", file=sys.stderr)
    digest = hashlib.sha256()
    remaining = file.size
    output = tempfile.NamedTemporaryFile(dir=directory, delete=False)
    temporary = Path(output.name)
    try:
        with output:
            while remaining:
                chunk = stream.read(min(BLOCK, remaining))
                if not chunk:
                    raise ValueError(f"Incomplete file: {file.name}")
                output.write(chunk)
                digest.update(chunk)
                remaining -= len(chunk)
            if stream.read(1) or digest.hexdigest() != file.sha256:
                raise ValueError(f"Size or SHA-256 mismatch: {file.name}")
        temporary.replace(directory / file.name)
    finally:
        temporary.unlink(missing_ok=True)


def fetch(preset: str, root: Path = Path("assets/raw")) -> Path:
    source = SOURCES[preset]
    directory = Path(root) / preset
    directory.mkdir(exist_ok=True, parents=True)
    needed = [file for file in source.files if not verified(directory / file.name, file)]
    if not needed:
        return directory / source.files[0].name

    if source.size is None:
        for file in needed:
            with request(f"{source.url}/{file.member}") as response:
                store(response, file, directory)
    else:
        with ArchiveReader(source.url, source.size) as reader, ZipFile(reader) as archive:
            for file in needed:
                info = archive.getinfo(file.member)
                if info.file_size != file.size or info.compress_size > file.size + BLOCK:
                    raise ValueError(f"Unexpected member size: {file.name}")
                reader.window = min(16 * BLOCK, info.compress_size + 65536)
                with archive.open(info) as stream:
                    store(stream, file, directory)
    return directory / source.files[0].name


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("preset", choices=SOURCES)
    parser.add_argument("--root", type=Path, default=Path("assets/raw"))
    args = parser.parse_args()
    try:
        print(fetch(args.preset, args.root))
    except (OSError, ValueError, HTTPException, KeyError, BadZipFile) as error:
        parser.exit(1, f"Could not fetch {args.preset}: {error}\n")


if __name__ == "__main__":
    main()
