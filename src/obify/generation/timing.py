from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

from obify.core.manifest import GeneratedVoiceoverSpec, load_manifest
from obify.core.run_context import utc_now_iso
from obify.core.transcription import Transcription, Word


class VoiceoverTimingError(RuntimeError):
    pass


@dataclass(frozen=True)
class VoiceoverTimingEntry:
    scene_id: str
    voiceover: str
    duration_sec: float


@dataclass(frozen=True)
class VoiceoverAlignmentEntry:
    scene_id: str
    voiceover: str
    duration_sec: float
    words: tuple[Word, ...]


@dataclass(frozen=True)
class VoiceoverTimingReconciliationIssue:
    level: str
    message: str
    scene_id: str | None = None


@dataclass(frozen=True)
class VoiceoverTimingReconciliationReport:
    ok: bool
    issues: tuple[VoiceoverTimingReconciliationIssue, ...]


def voiceover_timing_cache_path(video_dir: Path) -> Path:
    return video_dir / "cache" / "timing" / "voiceover.json"


def voiceover_alignment_cache_path(video_dir: Path) -> Path:
    return video_dir / "cache" / "timing" / "voiceover_alignment.json"


def voiceover_alignment_sidecar_path(voiceover_path: Path) -> Path:
    return voiceover_path.with_suffix(voiceover_path.suffix + ".alignment.json")


def write_voiceover_timing_cache(
    video_dir: Path,
    entries: Sequence[VoiceoverTimingEntry],
    *,
    merge_existing: bool = False,
) -> Path:
    path = voiceover_timing_cache_path(video_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    if merge_existing and path.exists():
        entries = _merged_cache_entries(path, entries)
    payload = {
        "version": 1,
        "generated_at": utc_now_iso(),
        "voiceovers": [_cache_entry_dict(entry) for entry in entries],
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    return path


def write_voiceover_alignment_cache(
    video_dir: Path,
    entries: Sequence[VoiceoverAlignmentEntry],
    *,
    merge_existing: bool = False,
) -> Path:
    path = voiceover_alignment_cache_path(video_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    if merge_existing and path.exists():
        entries = _merged_cache_entries(path, entries)
    payload = {
        "version": 1,
        "generated_at": utc_now_iso(),
        "voiceovers": [_alignment_entry_dict(entry) for entry in entries],
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    return path


def _merged_cache_entries(path: Path, entries):
    data = json.loads(path.read_text(encoding="utf-8"))
    existing = data.get("voiceovers") if isinstance(data, dict) else None
    merged = {
        str(entry["scene_id"]): entry
        for entry in existing or []
        if isinstance(entry, dict) and entry.get("scene_id")
    }
    for entry in entries:
        value = asdict(entry)
        merged[str(value["scene_id"])] = value
    return list(merged.values())


def _cache_entry_dict(entry) -> dict:
    return entry if isinstance(entry, dict) else asdict(entry)


def _alignment_entry_dict(entry) -> dict:
    value = _cache_entry_dict(entry)
    return {
        "scene_id": value["scene_id"],
        "voiceover": value["voiceover"],
        "duration_sec": value["duration_sec"],
        "words": [
            {
                "start": word["start"],
                "end": word["end"],
                "text": word["text"],
            }
            for word in value["words"]
        ],
    }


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


def load_voiceover_alignment_cache(video_dir: Path) -> dict[str, Transcription]:
    path = voiceover_alignment_cache_path(video_dir)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("voiceovers") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise VoiceoverTimingError(f"invalid voiceover alignment cache: {path}")
    alignments: dict[str, Transcription] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        scene_id = entry.get("scene_id")
        words_raw = entry.get("words")
        if not isinstance(scene_id, str) or not isinstance(words_raw, list):
            continue
        words = []
        for word in words_raw:
            if not isinstance(word, dict):
                continue
            try:
                words.append(
                    Word(
                        start=float(word["start"]),
                        end=float(word["end"]),
                        text=str(word["text"]),
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue
        if words:
            alignments[scene_id] = Transcription(words=words)
    return alignments


def load_voiceover_sidecar_alignment(voiceover_path: Path) -> Transcription | None:
    path = voiceover_alignment_sidecar_path(voiceover_path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    transcription = transcription_from_elevenlabs_forced_alignment(data.get("forced_alignment"))
    if transcription is not None:
        return transcription
    return transcription_from_elevenlabs_alignment(data.get("alignment"))


def transcription_from_elevenlabs_forced_alignment(value: object) -> Transcription | None:
    if not isinstance(value, dict):
        return None
    raw_words = value.get("words")
    if not isinstance(raw_words, list):
        return None
    words: list[Word] = []
    for raw_word in raw_words:
        if not isinstance(raw_word, dict):
            continue
        try:
            text = str(raw_word["text"])
            start = float(raw_word["start"])
            end = float(raw_word["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not text.strip():
            continue
        words.append(Word(start=start, end=end, text=text))
    if not words:
        return None
    return Transcription(words=words)


def transcription_from_elevenlabs_alignment(value: object) -> Transcription | None:
    if not isinstance(value, dict):
        return None
    characters = value.get("characters")
    starts = value.get("character_start_times_seconds")
    ends = value.get("character_end_times_seconds")
    if not (isinstance(characters, list) and isinstance(starts, list) and isinstance(ends, list)):
        return None

    count = min(len(characters), len(starts), len(ends))
    words: list[Word] = []
    chars: list[str] = []
    start_sec: float | None = None
    end_sec: float | None = None
    in_tag = False

    def flush() -> None:
        nonlocal chars, start_sec, end_sec
        text = "".join(chars).strip()
        if text and start_sec is not None and end_sec is not None:
            words.append(Word(start=start_sec, end=end_sec, text=text))
        chars = []
        start_sec = None
        end_sec = None

    for index in range(count):
        char = str(characters[index])
        try:
            char_start = float(starts[index])
            char_end = float(ends[index])
        except (TypeError, ValueError):
            continue
        if char == "[":
            flush()
            in_tag = True
            continue
        if in_tag:
            if char == "]":
                in_tag = False
            continue
        if char.isspace():
            flush()
            continue
        if start_sec is None:
            start_sec = char_start
        end_sec = char_end
        chars.append(char)
    flush()
    if not words:
        return None
    return Transcription(words=words)


def reconcile_voiceover_timing(
    video_dir: Path,
    scene_list,
    *,
    tolerance_sec: float = 0.25,
) -> VoiceoverTimingReconciliationReport:
    issues: list[VoiceoverTimingReconciliationIssue] = []
    voiceover_scene_ids = {
        scene.id
        for scene in scene_list.scenes
        if scene.voiceover_path is not None
    }
    if not voiceover_scene_ids:
        return VoiceoverTimingReconciliationReport(ok=True, issues=())

    try:
        cached = load_voiceover_timing_cache(video_dir)
    except Exception as exc:
        return VoiceoverTimingReconciliationReport(
            ok=False,
            issues=(
                VoiceoverTimingReconciliationIssue(
                    "error",
                    f"voiceover timing cache is invalid: {exc}",
                ),
            ),
        )

    if not cached:
        return VoiceoverTimingReconciliationReport(
            ok=True,
            issues=(
                VoiceoverTimingReconciliationIssue(
                    "warning",
                    "voiceover timing cache is missing; render will use probed voiceover durations",
                ),
            ),
        )

    for scene in scene_list.scenes:
        if scene.voiceover_path is None:
            continue
        cached_duration = cached.get(scene.id)
        if cached_duration is None:
            issues.append(
                VoiceoverTimingReconciliationIssue(
                    "warning",
                    "voiceover timing cache is missing this scene",
                    scene.id,
                )
            )
            continue
        tolerance = max(tolerance_sec, scene.duration_sec * 0.05)
        drift = abs(float(cached_duration) - scene.duration_sec)
        if drift > tolerance:
            issues.append(
                VoiceoverTimingReconciliationIssue(
                    "error",
                    (
                        f"voiceover timing cache duration {cached_duration:.2f}s differs from "
                        f"measured scene duration {scene.duration_sec:.2f}s by {drift:.2f}s"
                    ),
                    scene.id,
                )
            )

    for scene_id in sorted(set(cached) - voiceover_scene_ids):
        issues.append(
            VoiceoverTimingReconciliationIssue(
                "warning",
                "voiceover timing cache contains scene not present in manifest",
                scene_id,
            )
        )

    return VoiceoverTimingReconciliationReport(
        ok=not any(issue.level == "error" for issue in issues),
        issues=tuple(issues),
    )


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
        if scene.voiceover is None:
            continue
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

    expected_voiceover_scenes = sum(1 for scene in manifest.scenes if scene.voiceover is not None)
    if require_complete and len(timings) != expected_voiceover_scenes:
        missing_text = ", ".join(missing) if missing else "unknown scenes"
        raise VoiceoverTimingError(
            f"voiceover timing is incomplete for {video_dir}: missing {missing_text}"
        )

    if len(timings) == expected_voiceover_scenes and timings:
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
