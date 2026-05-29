from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StillImageMetadata:
    width: int
    height: int
    format: str

    @property
    def aspect_ratio(self) -> float:
        return self.width / self.height


@dataclass(frozen=True)
class AssetQualityIssue:
    level: str
    message: str


def inspect_still_quality(
    path: Path,
    *,
    output_width: int,
    output_height: int,
    min_usable_side: int = 320,
) -> list[AssetQualityIssue]:
    metadata = read_still_metadata(path)
    if metadata is None:
        return [
            AssetQualityIssue(
                "warning",
                f"still visual dimensions could not be inspected: {path}",
            )
        ]

    issues: list[AssetQualityIssue] = []
    if metadata.width < min_usable_side or metadata.height < min_usable_side:
        issues.append(
            AssetQualityIssue(
                "error",
                (
                    f"still visual is too small for quality rendering: {path} "
                    f"({metadata.width}x{metadata.height})"
                ),
            )
        )
        return issues

    if metadata.width < output_width or metadata.height < output_height:
        issues.append(
            AssetQualityIssue(
                "warning",
                (
                    f"still visual is below output resolution: {path} "
                    f"({metadata.width}x{metadata.height} for {output_width}x{output_height})"
                ),
            )
        )

    output_aspect = output_width / output_height
    aspect_delta = abs(metadata.aspect_ratio - output_aspect) / output_aspect
    if aspect_delta > 0.25:
        issues.append(
            AssetQualityIssue(
                "warning",
                (
                    f"still visual aspect ratio may need heavy crop/padding: {path} "
                    f"({metadata.width}x{metadata.height} for {output_width}x{output_height})"
                ),
            )
        )

    return issues


def read_still_metadata(path: Path) -> StillImageMetadata | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    return _png_metadata(data) or _jpeg_metadata(data) or _webp_metadata(data)


def file_fingerprint(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _png_metadata(data: bytes) -> StillImageMetadata | None:
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 24:
        return None
    if data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    if width <= 0 or height <= 0:
        return None
    return StillImageMetadata(width=width, height=height, format="png")


def _jpeg_metadata(data: bytes) -> StillImageMetadata | None:
    if not data.startswith(b"\xff\xd8"):
        return None
    index = 2
    while index + 9 < len(data):
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        index += 2
        if marker in {0xD8, 0xD9}:
            continue
        if index + 2 > len(data):
            return None
        segment_length = int.from_bytes(data[index:index + 2], "big")
        if segment_length < 2 or index + segment_length > len(data):
            return None
        if marker in {
            0xC0,
            0xC1,
            0xC2,
            0xC3,
            0xC5,
            0xC6,
            0xC7,
            0xC9,
            0xCA,
            0xCB,
            0xCD,
            0xCE,
            0xCF,
        }:
            if segment_length < 7:
                return None
            height = int.from_bytes(data[index + 3:index + 5], "big")
            width = int.from_bytes(data[index + 5:index + 7], "big")
            if width <= 0 or height <= 0:
                return None
            return StillImageMetadata(width=width, height=height, format="jpeg")
        index += segment_length
    return None


def _webp_metadata(data: bytes) -> StillImageMetadata | None:
    if len(data) < 30 or not data.startswith(b"RIFF") or data[8:12] != b"WEBP":
        return None
    chunk = data[12:16]
    if chunk == b"VP8X" and len(data) >= 30:
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
        return StillImageMetadata(width=width, height=height, format="webp")
    if chunk == b"VP8 " and len(data) >= 30:
        width = int.from_bytes(data[26:28], "little") & 0x3FFF
        height = int.from_bytes(data[28:30], "little") & 0x3FFF
        if width > 0 and height > 0:
            return StillImageMetadata(width=width, height=height, format="webp")
    return None
