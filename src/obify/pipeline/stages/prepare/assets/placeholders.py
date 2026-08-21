from __future__ import annotations

import struct
import zlib
from pathlib import Path

from obify.domain import AssetRequest

def _placeholder_body(request: AssetRequest) -> str:
    lines = [
        f"asset_request_id: {request.request_id}",
        f"kind: {request.kind}",
        f"scene_id: {request.scene_id or ''}",
        f"beat_id: {request.beat_id or ''}",
        f"duration_sec: {request.duration_sec or ''}",
        f"prompt: {request.prompt or ''}",
        f"style_tags: {', '.join(request.style_tags)}",
    ]
    return "\n".join(lines) + "\n"

def _write_placeholder_png(path: Path, request: AssetRequest) -> None:
    width = 1280
    height = 720
    background = _placeholder_color(request.request_id)
    accent = tuple(min(255, channel + 42) for channel in background)
    dark = tuple(max(0, channel - 18) for channel in background)
    accent_pixel = bytes(accent)
    background_pixel = bytes(background)
    dark_pixel = bytes(dark)
    border = b"\x00" + accent_pixel * width
    row_a = b"\x00" + accent_pixel * 18 + background_pixel * (width - 36) + accent_pixel * 18
    row_b = b"\x00" + accent_pixel * 18 + dark_pixel * (width - 36) + accent_pixel * 18
    rows = []
    for y in range(height):
        if y < 18 or y >= height - 18:
            rows.append(border)
        elif (y // 80) % 2 == 0:
            rows.append(row_a)
        else:
            rows.append(row_b)
    raw = b"".join(rows)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + _png_chunk(b"IDAT", zlib.compress(raw, level=6))
        + _png_chunk(b"IEND", b"")
    )

def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    checksum = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", checksum)

def _placeholder_color(seed: str) -> tuple[int, int, int]:
    total = sum(ord(char) for char in seed)
    palette = (
        (28, 40, 60),
        (35, 54, 42),
        (57, 42, 62),
        (70, 58, 30),
        (30, 63, 70),
    )
    return palette[total % len(palette)]

