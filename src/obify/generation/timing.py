from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

from obify.core.manifest import GeneratedVoiceoverSpec, load_manifest
from obify.core.run_context import utc_now_iso


class VoiceoverTimingError(RuntimeError):
    pass


@dataclass(frozen=True)
class VoiceoverTimingEntry:
    scene_id: str
    voiceover: str
    duration_sec: float


def voiceover_timing_cache_path(video_dir: Path) -> Path:
    return video_dir / "cache" / "timing" / "voiceover.json"


def write_voiceover_timing_cache(
    video_dir: Path,
    entries: Sequence[VoiceoverTimingEntry],
) -> Path:
    path = voiceover_timing_cache_path(video_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "generated_at": utc_now_iso(),
        "voiceovers": [asdict(entry) for entry in entries],
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    return path


def load_voiceover_timing_cache(video_dir: Path) -> dict[str, float]:
    path = voiceover_timing_cache_path(video_dir)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("voiceovers") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise VoiceoverTimingError(f"invalid voiceover timing cache: {path}")
    timings: dict[str, float] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        scene_id = entry.get("scene_id")
        duration = entry.get("duration_sec")
        if isinstance(scene_id, str) and duration is not None:
            timings[scene_id] = float(duration)
    return timings


def refresh_voiceover_timing_cache(
    video_dir: Path,
    *,
    require_complete: bool = False,
) -> dict[str, float]:
    manifest = load_manifest(video_dir / "manifest.yaml")
    entries: list[VoiceoverTimingEntry] = []
    timings: dict[str, float] = {}
    missing: list[str] = []

    for scene in manifest.scenes:
        voiceover_path = _voiceover_path(video_dir, scene.voiceover)
        if not voiceover_path.exists():
            missing.append(scene.id)
            if require_complete:
                raise VoiceoverTimingError(
                    f"scene {scene.id!r} is missing voiceover output: {voiceover_path}"
                )
            continue
        duration_sec = probe_media_duration_sec(voiceover_path)
        timings[scene.id] = duration_sec
        entries.append(
            VoiceoverTimingEntry(
                scene_id=scene.id,
                voiceover=_relative_to(video_dir, voiceover_path),
                duration_sec=duration_sec,
            )
        )

    if require_complete and len(timings) != len(manifest.scenes):
        missing_text = ", ".join(missing) if missing else "unknown scenes"
        raise VoiceoverTimingError(
            f"voiceover timing is incomplete for {video_dir}: missing {missing_text}"
        )

    if len(timings) == len(manifest.scenes) and timings:
        write_voiceover_timing_cache(video_dir, entries)
    return timings


def probe_media_duration_sec(path: Path) -> float:
    fake_duration = _fake_voiceover_duration(path)
    if fake_duration is not None:
        return fake_duration

    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise VoiceoverTimingError("ffprobe is required to measure voiceover duration")

    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise VoiceoverTimingError(f"ffprobe could not read voiceover media: {path}")

    try:
        data = json.loads(proc.stdout or "{}")
        duration_raw = data.get("format", {}).get("duration")
        if duration_raw is None:
            raise VoiceoverTimingError(f"ffprobe did not return duration metadata: {path}")
        return float(duration_raw)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise VoiceoverTimingError(f"ffprobe returned invalid metadata for: {path}") from exc


def _fake_voiceover_duration(path: Path) -> float | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    marker = b"obify fake generation\n"
    if not raw.startswith(marker):
        return None
    try:
        payload = json.loads(raw[len(marker) :].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("asset_type") != "voiceover":
        return None
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return 1.0
    words = max(1, len(prompt.split()))
    return round(max(1.0, words / 2.5), 2)


def _voiceover_path(video_dir: Path, voiceover: str | GeneratedVoiceoverSpec) -> Path:
    if isinstance(voiceover, GeneratedVoiceoverSpec):
        raw = voiceover.output
    else:
        raw = voiceover
    return (video_dir / raw).resolve()


def _relative_to(base: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return str(path)
