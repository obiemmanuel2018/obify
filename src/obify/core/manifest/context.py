from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from obify.core.channel import load_channel_briefing, load_channel_defaults
from obify.core.duration import FFprobeError, probe_duration_sec


@dataclass(frozen=True)
class ManifestPromptPaths:
    voiceover: Path | None = None
    music: Path | None = None
    stills: Path | None = None
    motion: Path | None = None


@dataclass(frozen=True)
class AssetRecord:
    kind: str
    path: str
    description: str | None = None


@dataclass(frozen=True)
class SentenceTiming:
    start_sec: float
    end_sec: float
    text: str


@dataclass(frozen=True)
class VoiceoverRecord:
    path: str
    duration_sec: float | None
    sentences: list[SentenceTiming] = field(default_factory=list)


@dataclass(frozen=True)
class ManifestContext:
    video_dir: Path
    channel_briefing: str | None
    voiceover_prompt: str | None
    music_prompt: str | None
    assets: list[AssetRecord]
    voiceovers: list[VoiceoverRecord]
    channel_defaults: dict[str, Any]

    @property
    def total_voiceover_duration_sec(self) -> float:
        return sum(vo.duration_sec or 0.0 for vo in self.voiceovers)

    def asset_inventory_text(self) -> str:
        if not self.assets:
            return "(no assets found)"
        sections: dict[str, list[str]] = {}
        for asset in self.assets:
            line = f"- {asset.path}"
            if asset.description:
                line += f" - {asset.description}"
            sections.setdefault(asset.kind, []).append(line)
        return "\n\n".join(
            f"### {kind}\n" + "\n".join(lines)
            for kind, lines in sections.items()
        )

    def whisper_summary_text(self) -> str:
        if not self.voiceovers:
            return "(no voiceover transcripts found)"
        blocks: list[str] = []
        for voiceover in self.voiceovers:
            total = (
                f"audio total: {voiceover.duration_sec:.2f}s"
                if voiceover.duration_sec is not None
                else "audio total: unknown"
            )
            lines = [
                f"- {s.start_sec:.2f}-{s.end_sec:.2f}: {s.text}"
                for s in voiceover.sentences
            ]
            body = "\n".join(lines) if lines else "(no words)"
            blocks.append(f"## {voiceover.path} ({total})\n{body}")
        return "\n\n".join(blocks)


def build_manifest_context(
    video_dir: Path,
    *,
    prompt_paths: ManifestPromptPaths | None = None,
) -> ManifestContext:
    video_dir = Path(video_dir)
    prompt_paths = prompt_paths or ManifestPromptPaths()
    voiceover_prompt = _prompt_path(
        video_dir,
        prompt_paths.voiceover,
        video_dir / "assets" / "voiceover" / "prompt.md",
    )
    music_prompt = _prompt_path(
        video_dir,
        prompt_paths.music,
        video_dir / "assets" / "music" / "prompt.md",
    )
    return ManifestContext(
        video_dir=video_dir,
        channel_briefing=load_channel_briefing(video_dir),
        voiceover_prompt=_read_optional_text(voiceover_prompt),
        music_prompt=_read_optional_text(music_prompt),
        assets=_collect_assets(video_dir, prompt_paths=prompt_paths),
        voiceovers=_collect_voiceovers(video_dir),
        channel_defaults=load_channel_defaults(video_dir),
    )


def _prompt_path(video_dir: Path, override: Path | None, default: Path) -> Path:
    if override is None:
        return default
    path = Path(override)
    if path.is_absolute():
        return path
    if path.exists():
        return path
    return video_dir / path


def _read_optional_text(path: Path) -> str | None:
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8").strip()
    return text or None


_SHOT_HEADER_RE = re.compile(
    r"^\s*#{1,6}\s*Shot\s+(?P<n>\d+)\s*[-–—]\s*(?P<title>.+?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_SHOT_FILENAME_RE = re.compile(
    r"^shot-(\d+)\.(?:png|jpg|jpeg|webp|mp4|mov|mkv|webm)$",
    re.IGNORECASE,
)
_SUPPORTED_ASSET_EXTENSIONS = {".mp3", ".mp4", ".png", ".jpg", ".jpeg"}


def _parse_shot_titles(prompt_md_path: Path) -> dict[int, str]:
    if not prompt_md_path.exists():
        return {}
    try:
        text = prompt_md_path.read_text(encoding="utf-8")
    except OSError:
        return {}
    return {
        int(match.group("n")): match.group("title").strip()
        for match in _SHOT_HEADER_RE.finditer(text)
    }


def _parse_asset_notes(prompt_md_path: Path) -> dict[str, str]:
    if not prompt_md_path.exists():
        return {}
    try:
        text = prompt_md_path.read_text(encoding="utf-8")
    except OSError:
        return {}
    notes: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = line.lstrip("-*").strip()
        match = re.match(
            r"`?(?P<path>.+?\.[A-Za-z0-9]{2,5})`?\s*[:\-–—]\s*(?P<desc>.+)$",
            line,
        )
        if not match:
            continue
        asset_path = match.group("path").strip().replace("\\", "/")
        description = match.group("desc").strip()
        notes[asset_path.lower()] = description
        notes[Path(asset_path).name.lower()] = description
    return notes


def _parse_asset_folder_notes(prompt_md_path: Path) -> dict[str, str]:
    notes = _parse_asset_notes(prompt_md_path)
    shot_titles = _parse_shot_titles(prompt_md_path)
    notes.update(shot_titles)
    return notes


def _shot_number_from_filename(filename: str) -> int | None:
    match = _SHOT_FILENAME_RE.match(filename)
    return int(match.group(1)) if match else None


def _collect_assets(
    video_dir: Path,
    *,
    prompt_paths: ManifestPromptPaths,
) -> list[AssetRecord]:
    still_prompt = _prompt_path(
        video_dir,
        prompt_paths.stills,
        video_dir / "assets" / "stills" / "prompt.md",
    )
    motion_prompt = _prompt_path(
        video_dir,
        prompt_paths.motion,
        video_dir / "assets" / "motion" / "prompt.md",
    )
    music_prompt = _prompt_path(
        video_dir,
        prompt_paths.music,
        video_dir / "assets" / "music" / "prompt.md",
    )
    still_notes = _parse_asset_folder_notes(still_prompt)
    motion_notes = _parse_asset_folder_notes(motion_prompt)
    music_notes = _parse_asset_notes(music_prompt)
    channel_dir = _channel_dir(video_dir)
    roots = [
        ("voiceover", video_dir / "assets" / "voiceover", None),
        ("stills", video_dir / "assets" / "stills", still_notes),
        ("motion", video_dir / "assets" / "motion", motion_notes),
        ("music", video_dir / "assets" / "music", music_notes),
    ]
    if channel_dir is not None:
        shared_voiceover_notes = None
        shared_still_notes = _parse_asset_folder_notes(
            channel_dir / "assets" / "stills" / "prompt.md"
        )
        shared_motion_notes = _parse_asset_folder_notes(
            channel_dir / "assets" / "motion" / "prompt.md"
        )
        shared_music_notes = _parse_asset_notes(
            channel_dir / "assets" / "music" / "prompt.md"
        )
        roots.extend([
            (
                "shared_voiceover",
                channel_dir / "assets" / "voiceover",
                shared_voiceover_notes,
            ),
            ("shared_stills", channel_dir / "assets" / "stills", shared_still_notes),
            ("shared_motion", channel_dir / "assets" / "motion", shared_motion_notes),
            ("shared_music", channel_dir / "assets" / "music", shared_music_notes),
        ])

    records: list[AssetRecord] = []
    for kind, root, titles in roots:
        if not root.exists():
            continue
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            if path.suffix.lower() not in _SUPPORTED_ASSET_EXTENSIONS:
                continue
            if any(part.lower() == "reference" for part in path.relative_to(root).parts):
                continue
            try:
                rel = path.relative_to(video_dir).as_posix()
            except ValueError:
                rel = f"../../{path.relative_to(video_dir.parent.parent).as_posix()}"
            description = None
            if titles is not None:
                shot_number = _shot_number_from_filename(path.name)
                if shot_number is not None:
                    description = titles.get(shot_number)
                if description is None:
                    description = _asset_note_for_path(titles, rel, path.name)
            records.append(AssetRecord(kind=kind, path=rel, description=description))
    return records


def _channel_dir(video_dir: Path) -> Path | None:
    if video_dir.parent.name == "videos":
        return video_dir.parent.parent
    return None


def _asset_note_for_path(notes: dict, rel_path: str, filename: str) -> str | None:
    return notes.get(rel_path.lower()) or notes.get(filename.lower())


def _collect_voiceovers(video_dir: Path) -> list[VoiceoverRecord]:
    cache_dir = video_dir / "cache" / "whisper"
    roots = [video_dir / "assets" / "voiceover"]
    channel_dir = _channel_dir(video_dir)
    if channel_dir is not None:
        roots.append(channel_dir / "assets" / "voiceover")

    records: list[VoiceoverRecord] = []
    for voiceover_dir in roots:
        if not voiceover_dir.exists():
            continue
        for audio in sorted(voiceover_dir.glob("*.mp3")):
            rel = _manifest_relative_path(audio, video_dir)
            duration = _probe_or_none(audio)
            sentences = _read_voiceover_sentences(audio, cache_dir)
            records.append(
                VoiceoverRecord(path=rel, duration_sec=duration, sentences=sentences)
            )
    return records


def _manifest_relative_path(path: Path, video_dir: Path) -> str:
    try:
        return path.relative_to(video_dir).as_posix()
    except ValueError:
        return f"../../{path.relative_to(video_dir.parent.parent).as_posix()}"


def _read_voiceover_sentences(audio: Path, cache_dir: Path) -> list[SentenceTiming]:
    cache_paths = [
        cache_dir / f"{audio.name}.transcription.json",
        audio.parent / f"{audio.name}.transcription.json",
    ]
    for cache_path in cache_paths:
        sentences = _read_sentences(cache_path)
        if sentences:
            return sentences
    return []


def _probe_or_none(path: Path) -> float | None:
    try:
        return probe_duration_sec(path)
    except FFprobeError:
        return None


def _read_sentences(cache_file: Path) -> list[SentenceTiming]:
    if not cache_file.exists():
        return []
    try:
        data = json.loads(cache_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    words = data.get("words", [])
    if not isinstance(words, list):
        return []
    return _sentence_timings(words)


def _sentence_timings(words: list[dict[str, Any]]) -> list[SentenceTiming]:
    sentences: list[SentenceTiming] = []
    current: list[str] = []
    start: float | None = None
    end = 0.0
    for raw in words:
        text = str(raw.get("text", "")).strip()
        if not text:
            continue
        if start is None:
            start = float(raw.get("start", 0.0))
        end = float(raw.get("end", start))
        current.append(text)
        if text[-1:] in {".", "?", "!"}:
            sentences.append(SentenceTiming(start, end, " ".join(current)))
            current = []
            start = None
    if current:
        sentences.append(SentenceTiming(start or 0.0, end, " ".join(current)))
    return sentences
