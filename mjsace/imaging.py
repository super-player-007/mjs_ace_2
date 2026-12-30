"""把 MaaFramework 返回的 BGR 图编码成 PNG，不依赖 Pillow。"""

from __future__ import annotations

import struct
import zlib

import numpy as np


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def encode_png(image: np.ndarray, level: int = 1) -> bytes:
    if image is None or image.size == 0:
        return b""
    height, width = image.shape[:2]
    channels = image.shape[2] if image.ndim == 3 else 1
    if channels == 4:
        image = image[:, :, :3]
        channels = 3
    if channels == 3:
        pixels = np.ascontiguousarray(image[:, :, ::-1])
    else:
        pixels = np.ascontiguousarray(image)
    raw = np.empty((height, 1 + width * channels), dtype=np.uint8)
    raw[:, 0] = 0
    raw[:, 1:] = pixels.reshape(height, width * channels)
    payload = zlib.compress(raw.tobytes(), max(1, min(int(level), 9)))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2 if channels == 3 else 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", payload)
        + _chunk(b"IEND", b"")
    )
