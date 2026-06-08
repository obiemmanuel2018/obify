from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from obify.generation.errors import GenerationOutputError
from obify.generation.models import AssetType, GenerationJob


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg"}


@dataclass(frozen=True)
class GeneratedOutputReport:
    path: Path
    asset_type: AssetType
    ok: bool
    detail: str


def inspect_generated_output(job: GenerationJob) -> GeneratedOutputReport:
    _check_exists(job.output_path)
    if _is_fake_output(job.output_path):
        return GeneratedOutputReport(
            path=job.output_path,
            asset_type=job.asset_type,
            ok=True,
            detail="fake provider output",
        )
    if job.asset_type == AssetType.STILL:
        return _inspect_still(job.output_path)
    if job.asset_type in {AssetType.MOTION, AssetType.VIDEO}:
        return _inspect_motion(job)
    if job.asset_type == AssetType.VOICEOVER:
        return _inspect_voiceover(job.output_path)
    if job.asset_type == AssetType.MUSIC:
        return _inspect_music(job.output_path)
    if job.asset_type == AssetType.SFX:
        return _inspect_sfx(job.output_path)
    raise GenerationOutputError(f"unsupported generated asset type: {job.asset_type.value}")


def _check_exists(path: Path) -> None:
    if not path.exists():
        raise GenerationOutputError(f"generated output missing: {path}")
    if not path.is_file():
        raise GenerationOutputError(f"generated output is not a file: {path}")
    if path.stat().st_size <= 0:
        raise GenerationOutputError(f"generated output is empty: {path}")


def _is_fake_output(path: Path) -> bool:
    try:
        return path.read_bytes()[:64].startswith(b"obify fake generation\n")
    except OSError:
        return False


def _inspect_still(path: Path) -> GeneratedOutputReport:
    suffix = path.suffix.lower()
    if suffix not in IMAGE_EXTENSIONS:
        raise GenerationOutputError(f"generated still has unsupported extension: {path}")
    header = path.read_bytes()[:16]
    image_format = _image_format(header)
    if image_format is None:
        raise GenerationOutputError(f"generated still is not a readable PNG, JPEG, or WebP: {path}")
    return GeneratedOutputReport(
        path=path,
        asset_type=AssetType.STILL,
        ok=True,
        detail=f"{image_format} image ok",
    )


def _image_format(header: bytes) -> str | None:
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"\xff\xd8"):
        return "jpeg"
    if header.startswith(b"RIFF") and b"WEBP" in header:
        return "webp"
    return None


def _inspect_motion(job: GenerationJob) -> GeneratedOutputReport:
    path = job.output_path
    if path.suffix.lower() not in VIDEO_EXTENSIONS:
        raise GenerationOutputError(f"generated {job.asset_type.value} has unsupported extension: {path}")
    probe = _ffprobe(path)
    if not probe.has_video:
        raise GenerationOutputError(f"generated {job.asset_type.value} has no video stream: {path}")
    expected = job.params.get("duration_sec")
    if expected is not None and probe.duration_sec is not None:
        expected_float = float(expected)
        if abs(probe.duration_sec - expected_float) > max(1.0, expected_float * 0.35):
            raise GenerationOutputError(
                f"generated motion duration {probe.duration_sec:.2f}s differs from "
                f"expected {expected_float:.2f}s: {path}"
            )
    return GeneratedOutputReport(path=path, asset_type=job.asset_type, ok=True, detail="video ok")


def _inspect_voiceover(path: Path) -> GeneratedOutputReport:
    if path.suffix.lower() not in AUDIO_EXTENSIONS:
        raise GenerationOutputError(f"generated voiceover has unsupported extension: {path}")
    _ffprobe(path)
    return GeneratedOutputReport(
        path=path,
        asset_type=AssetType.VOICEOVER,
        ok=True,
        detail="audio ok",
    )


def _inspect_music(path: Path) -> GeneratedOutputReport:
    if path.suffix.lower() not in AUDIO_EXTENSIONS:
        raise GenerationOutputError(f"generated music has unsupported extension: {path}")
    _ffprobe(path)
    return GeneratedOutputReport(
        path=path,
        asset_type=AssetType.MUSIC,
        ok=True,
        detail="audio ok",
    )


def _inspect_sfx(path: Path) -> GeneratedOutputReport:
    if path.suffix.lower() not in AUDIO_EXTENSIONS:
        raise GenerationOutputError(f"generated sound effect has unsupported extension: {path}")
    _ffprobe(path)
    return GeneratedOutputReport(
        path=path,
        asset_type=AssetType.SFX,
        ok=True,
        detail="audio ok",
    )


@dataclass(frozen=True)
class _ProbeReport:
    duration_sec: float | None
    has_video: bool = False


def _ffprobe(path: Path) -> _ProbeReport:
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        return _ProbeReport(duration_sec=None, has_video=True)
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise GenerationOutputError(f"ffprobe could not read generated media: {path}")
    try:
        data = json.loads(proc.stdout or "{}")
        duration_raw = data.get("format", {}).get("duration")
        duration = float(duration_raw) if duration_raw is not None else None
        streams = data.get("streams") or []
        has_video = any(
            isinstance(stream, dict) and stream.get("codec_type") == "video"
            for stream in streams
        )
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise GenerationOutputError(f"ffprobe returned invalid metadata for: {path}") from exc
    return _ProbeReport(duration_sec=duration, has_video=has_video)
