from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def channel_dir_for_video(video_dir: Path) -> Path | None:
    """Return the channel directory for .../channels/<channel>/videos/<video>."""
    video_dir = Path(video_dir).resolve()
    if video_dir.parent.name != "videos":
        return None
    return video_dir.parent.parent


def load_channel_defaults(video_dir: Path) -> dict[str, Any]:
    channel_dir = channel_dir_for_video(video_dir)
    if channel_dir is None:
        return {}
    path = channel_dir / "channel.yaml"
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: top-level must be a mapping")
    defaults = raw.get("defaults", {}) or {}
    if not isinstance(defaults, dict):
        raise ValueError(f"{path}: defaults must be a mapping")
    return defaults


def merge_manifest_with_channel_defaults(manifest_data: dict, defaults: dict) -> dict:
    if not defaults:
        return manifest_data
    merged = dict(manifest_data)
    output_defaults = defaults.get("output", {}) or {}
    if output_defaults:
        output = dict(output_defaults)
        output.update(merged.get("output", {}) or {})
        merged["output"] = output
    audio_defaults = defaults.get("audio", {}) or {}
    if audio_defaults:
        audio = dict(audio_defaults)
        audio.update(merged.get("audio", {}) or {})
        merged["audio"] = audio
    return merged
