from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from obify.domain import VoiceoverAlignment, VoiceoverPlan, VoiceoverProcessingPolicy
from obify.pipeline.contracts.context import PipelineContext

from .alignment import (
    forced_alignment_from_alignment,
    retime_alignment,
    write_alignment_sidecar_from_alignment,
)
from .text import is_text_voiceover


def processed_voiceover(
    *,
    context: PipelineContext,
    raw_voiceover: VoiceoverPlan,
    raw_alignment: VoiceoverAlignment | None,
    output_path: Path,
    policy: VoiceoverProcessingPolicy,
    ffmpeg_exe: str,
    ffprobe_exe: str,
) -> tuple[VoiceoverPlan, VoiceoverAlignment | None]:
    raw_path = Path(raw_voiceover.path)
    processed_duration = process_voiceover_media(
        raw_path,
        output_path,
        raw_duration_sec=raw_voiceover.duration_sec,
        speed_multiplier=policy.speed_multiplier,
        ffmpeg_exe=ffmpeg_exe,
        ffprobe_exe=ffprobe_exe,
    )
    alignment = (
        retime_alignment(
            raw_alignment,
            speed_multiplier=policy.speed_multiplier,
            duration_sec=processed_duration,
        )
        if raw_alignment is not None
        else None
    )
    metadata = dict(raw_voiceover.metadata)
    metadata.pop("alignment", None)
    metadata.pop("forced_alignment", None)
    metadata.update(
        {
            "speed_multiplier": policy.speed_multiplier,
            "raw_duration_sec": raw_voiceover.duration_sec,
            "processed_duration_sec": processed_duration,
            "raw_source_path": context.project.relative_path(raw_path),
            "duration_source": "estimated" if is_text_voiceover(output_path) else "ffprobe",
        }
    )
    if alignment is not None:
        metadata["forced_alignment"] = forced_alignment_from_alignment(alignment)
        metadata["alignment_source"] = alignment.source
        write_alignment_sidecar_from_alignment(output_path, alignment)
    return (
        VoiceoverPlan(
            asset_id=raw_voiceover.asset_id,
            path=output_path.as_posix(),
            duration_sec=processed_duration,
            provider=raw_voiceover.provider,
            voice_id=raw_voiceover.voice_id,
            metadata=metadata,
        ),
        alignment,
    )


def process_voiceover_media(
    source_path: Path,
    output_path: Path,
    *,
    raw_duration_sec: float,
    speed_multiplier: float,
    ffmpeg_exe: str,
    ffprobe_exe: str,
) -> float:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_name(
        f".{output_path.stem}.tempo.tmp{output_path.suffix}"
    )
    temporary_path.unlink(missing_ok=True)
    try:
        if is_text_voiceover(source_path) or abs(speed_multiplier - 1.0) < 0.000001:
            shutil.copy2(source_path, temporary_path)
        else:
            command = [
                ffmpeg_exe,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(source_path),
                "-filter:a",
                f"atempo={speed_multiplier:.6f}",
                "-vn",
                "-c:a",
                "libmp3lame" if output_path.suffix.lower() == ".mp3" else "aac",
                "-b:a",
                "192k",
                str(temporary_path),
            ]
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise ValueError(f"FFmpeg could not process voiceover speed: {exc}") from exc
            if result.returncode != 0 or not temporary_path.exists():
                detail = result.stderr.strip() or "FFmpeg did not create processed voiceover"
                raise ValueError(f"FFmpeg voiceover speed processing failed: {detail}")
        duration = (
            round(raw_duration_sec / speed_multiplier, 3)
            if is_text_voiceover(source_path) or abs(speed_multiplier - 1.0) < 0.000001
            else probe_duration_with_exe(temporary_path, ffprobe_exe)
        )
        if duration is None:
            raise ValueError(f"could not measure processed voiceover duration with {ffprobe_exe}")
        temporary_path.replace(output_path)
        return duration
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def probe_duration_with_exe(path: Path, executable: str) -> float | None:
    command = [
        executable,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=nw=1:nk=1",
        str(path),
    ]
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
        return round(float(result.stdout.strip()), 3)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
