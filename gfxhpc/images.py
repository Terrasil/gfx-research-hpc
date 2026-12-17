"""Linear float32 measurements and a separate, display-only sRGB preview."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

PIXEL_BYTES = 12


def rmse(image: bytes | bytearray, reference: bytes | bytearray) -> float:
    if not image or len(image) % PIXEL_BYTES or len(image) != len(reference):
        raise ValueError("Mismatched or incomplete RGB images")
    pixels = memoryview(image).cast("f")
    target = memoryview(reference).cast("f")
    squared = math.fsum((a - b) ** 2 for a, b in zip(pixels, target, strict=True))
    if not math.isfinite(squared):
        raise ValueError("Non-finite radiance")
    return math.sqrt(squared / len(pixels))


def select_rows(image: bytes | bytearray, width: int, rows: list[int]) -> bytes:
    stride = width * PIXEL_BYTES
    return b"".join(image[y * stride : (y + 1) * stride] for y in rows)


def _display_channel(value: float) -> int:
    if value <= 0.0031308:
        transformed = 12.92 * value
    else:
        transformed = 1.055 * value ** (1 / 2.4) - 0.055
    return max(0, min(255, round(255 * transformed)))


def _chunk(kind: bytes, data: bytes) -> bytes:
    checksum = zlib.crc32(kind + data)
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", checksum)


def preview(path: Path, width: int, height: int, image: bytes | bytearray) -> None:
    if len(image) != width * height * PIXEL_BYTES:
        raise ValueError("Incorrect preview dimensions")
    pixels = memoryview(image).cast("f")
    stride = width * 3
    scanlines = bytearray()
    for y in range(height):
        scanlines.append(0)
        row = pixels[y * stride : (y + 1) * stride]
        scanlines.extend(_display_channel(value) for value in row)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"sRGB", b"\x00")
        + _chunk(b"IDAT", zlib.compress(scanlines, level=3))
        + _chunk(b"IEND", b"")
    )
