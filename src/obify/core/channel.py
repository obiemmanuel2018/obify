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


def _read_channel_yaml(video_dir: Path) -> dict[str, Any]:
    """Return the parsed channel.yaml for a video dir, or {} if not present."""
    channel_dir = channel_dir_for_video(video_dir)
    if channel_dir is None:
        return {}
    path = channel_dir / "channel.yaml"
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: top-level must be a mapping")
    return raw


def load_channel_defaults(video_dir: Path) -> dict[str, Any]:
    raw = _read_channel_yaml(video_dir)
    defaults = raw.get("defaults", {}) or {}
    if not isinstance(defaults, dict):
        channel_dir = channel_dir_for_video(video_dir)
        path = channel_dir / "channel.yaml" if channel_dir else "channel.yaml"
        raise ValueError(f"{path}: defaults must be a mapping")
    return defaults


def load_channel_briefing(video_dir: Path) -> str | None:
    """Return the channel's optional `briefing` field as plain text, or None.

    The briefing is a free-form note describing the channel's audience,
    voice, pacing target, and house style. The manifest builder prepends it
    to the user prompt so the agent generates output tuned to the channel.
    """
    raw = _read_channel_yaml(video_dir)
    briefing = raw.get("briefing")
    if not isinstance(briefing, str):
        return None
    stripped = briefing.strip()
    return stripped or None


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base. The override wins at every leaf.

    Nested mappings are merged key-by-key so partial overrides do not erase
    sibling keys (e.g. setting audio.voiceover_gain_db must not drop a
    channel-level audio.voiceover_cleanup block).
    """
    merged = dict(base)
    for key, override_value in override.items():
        base_value = merged.get(key)
        if isinstance(base_value, dict) and isinstance(override_value, dict):
            merged[key] = _deep_merge(base_value, override_value)
        else:
            merged[key] = override_value
    return merged


def merge_manifest_with_channel_defaults(manifest_data: dict, defaults: dict) -> dict:
    if not defaults:
        return manifest_data
    merged = dict(manifest_data)
    for section in ("output", "audio", "generation"):
        section_defaults = defaults.get(section) or {}
        if not section_defaults:
            continue
        section_override = merged.get(section) or {}
        merged[section] = _deep_merge(section_defaults, section_override)
    return merged
